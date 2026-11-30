from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlencode

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from dispatch import config, db, scans, sync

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


def _link(since, **params):
    return "/v1/shipments/changes?" + urlencode({"since": since.isoformat(), **params})


@app.get("/v1/shipments/changes")
def shipment_changes(since: datetime, page: int = 1, cursor: Optional[str] = None):
    size = config.PAGE_SIZE
    with db.connection() as conn:
        if config.SYNC_CURSOR == "keyset" and (cursor or page == 1):
            after = sync.decode_cursor(cursor) if cursor else (since - timedelta(seconds=config.SYNC_OVERLAP_SECONDS), 0)
            rows = sync.keyset_page(conn, after[0], after[1], size)
            nxt = sync.encode_cursor(rows[-1]["updated_at"], rows[-1]["id"]) if len(rows) == size else None
            return {
                "mode": "keyset",
                "data": rows,
                "next_cursor": nxt,
                "next": _link(since, cursor=nxt) if nxt else None,
            }
        if config.SYNC_CURSOR == "keyset":
            rows = sync.stable_offset_page(conn, since, page, size)
        else:
            rows = sync.offset_page(conn, since, page, size)
        return {
            "mode": "offset",
            "data": rows,
            "page": page,
            "next": _link(since, page=page + 1) if len(rows) == size else None,
        }
