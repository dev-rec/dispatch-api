from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from dispatch import config, db, scans

app = FastAPI(title="Corran Freight dispatch API")


@app.get("/health")
def health():
    return {"ok": True, "sync_cursor": config.SYNC_CURSOR}


class Scan(BaseModel):
    shipment_id: int
    courier_id: int
    hub: str
    status: str


@app.post("/v1/scans")
def post_scan(scan: Scan):
    with db.connection() as conn:
        if not scans.record_scan(conn, scan.shipment_id, scan.courier_id, scan.hub, scan.status):
            raise HTTPException(404, "unknown shipment")
    return {"ok": True}
