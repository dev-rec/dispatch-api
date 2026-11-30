from datetime import datetime

from fastapi.testclient import TestClient

from dispatch import app as app_module
from dispatch import config,reconcile, sync

SINCE = datetime.fromisoformat("2026-11-25T18:00:00+01:00")


def test_cursor_keeps_microseconds():
    ts = datetime.fromisoformat("2026-11-25T20:00:00.123456+01:00")
    assert sync.decode_cursor(sync.encode_cursor(ts, 42)) == (ts, 42)


def test_keyset_sync_survives_ties_and_mid_sync_updates(db):
    copy, after, pages = {}, (SINCE, 0), 0
    while True:
        rows = sync.keyset_page(db, after[0], after[1], 100)
        if not rows:
            break
        pages += 1
        copy.update({r["id"]: r["updated_at"] for r in rows})
        after = sync.decode_cursor(sync.encode_cursor(rows[-1]["updated_at"], rows[-1]["id"]))
        if pages == 3:
            db.execute("UPDATE shipments SET updated_at = clock_timestamp() WHERE id % 50 = 0")
    truth = {r["id"]: r["updated_at"] for r in db.execute("SELECT id, updated_at FROM shipments")}
    assert [i for i in truth if i not in copy] == []
    assert [i for i in truth if copy.get(i) != truth[i]] == []


def test_legacy_page_path_is_stable(db):
    p1 = sync.stable_offset_page(db, SINCE, 1, 400)
    p2 = sync.stable_offset_page(db, SINCE, 2, 400)
    keys = [(r["updated_at"], r["id"]) for r in p1 + p2]
    assert keys == sorted(keys) and len(set(keys)) == 800


def test_endpoint_offset_mode(db, monkeypatch):
    monkeypatch.setattr(config, "SYNC_CURSOR", "offset")
    monkeypatch.setattr(config, "PAGE_SIZE", 500)
    body = TestClient(app_module.app).get("/v1/shipments/changes", params={"since": SINCE.isoformat()}).json()
    assert body["mode"] == "offset" and len(body["data"]) == 500 and "page=2" in body["next"]


def test_endpoint_keyset_mode_and_old_page_requests(db, monkeypatch):
    monkeypatch.setattr(config, "SYNC_CURSOR", "keyset")
    monkeypatch.setattr(config, "PAGE_SIZE", 500)
    client = TestClient(app_module.app)
    first = client.get("/v1/shipments/changes", params={"since": SINCE.isoformat()}).json()
    assert first["mode"] == "keyset" and first["next_cursor"]
    second = client.get(first["next"]).json()
    assert len({r["id"] for r in first["data"] + second["data"]}) == 1000
    old = client.get("/v1/shipments/changes", params={"since": SINCE.isoformat(), "page": 2}).json()
    assert old["mode"] == "offset" and len(old["data"]) == 500


def test_scan_updates_shipment(db):
    client = TestClient(app_module.app)
    r = client.post("/v1/scans", json={"shipment_id": 7, "courier_id": 311, "hub": "IBD-RING", "status": "in_transit"})
    assert r.status_code == 200
    row = db.execute("SELECT status, scan_count FROM shipments WHERE id = 7").fetchone()
    assert row == {"status": "in_transit", "scan_count": 1}


def test_overlap_covers_the_reconcile_deadline():
    assert config.SYNC_OVERLAP_SECONDS >=2 * reconcile.TIMEOUT_S
