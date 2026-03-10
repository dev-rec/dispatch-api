from fastapi.testclient import TestClient

from dispatch import app as app_module


def test_scan_updates_shipment(db):
    client = TestClient(app_module.app)
    r = client.post("/v1/scans", json={"shipment_id": 7, "courier_id": 311, "hub": "IBD-RING", "status": "in_transit"})
    assert r.status_code == 200
    row = db.execute("SELECT status, scan_count FROM shipments WHERE id = 7").fetchone()
    assert row == {"status": "in_transit", "scan_count": 1}
