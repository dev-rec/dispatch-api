import psycopg
from fastapi.testclient import TestClient

from dispatch import app, config, larkspan, reconcile, scans


def test_late_hub_close_reaches_larkspan (db):
    client, copy = TestClient(app.app), {}
    db.execute("UPDATE shipments SET dest_hub = 'IBD-RING', last_scan_at = updated_at WHERE id <=5")

    def export(ids):
        scans.record_scan(db,1000, 311, "LOS-APAPA", "at_hub")
        copy.update(larkspan.pull(client, "2026-11-25"))

    with psycopg.connect(config.DATABASE_URL) as late:
        reconcile.reconcile_hub(late, "IBD-RING", "2026-11-25", export=export)
    copy.update(larkspan.pull(client, larkspan.high_water(copy)))
    rows = db.execute("SELECT id, updated_at FROM shipments WHERE id <= 5").fetchall()
    assert [r["id"] for r in rows if copy[r["id"]] != r["updated_at"]] == []