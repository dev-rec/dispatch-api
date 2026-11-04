"""Partner sync: GET /v1/shipments/changes (Larkspan pulls this every night).

Two ways of paging, picked by SYNC_CURSOR in .env:

offset  The original page= paging: ORDER BY updated_at, LIMIT/OFFSET.
        Bulk imports give hundreds of rows the same updated_at, so the order
        inside a tie isn't stable between pages, and any row updated during
        the sync shifts every later offset. Rows get skipped or stay stale on
        the partner side (the drift tickets since September).

keyset  Cursor on (updated_at, id), sent as an opaque token with full
        microsecond precision. A row updated mid-sync moves past the cursor and
        is picked up on a later page, so nothing is skipped. Old page= requests
        keep working (stable order by updated_at, id).
"""
import base64
from datetime import datetime

COLUMNS = "id, tracking_no, partner_id, status, origin_hub, dest_hub, updated_at"


def encode_cursor(updated_at, shipment_id):
    raw = f"{updated_at.isoformat(timespec='microseconds')}|{shipment_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(token):
    raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
    ts, shipment_id = raw.rsplit("|", 1)
    return datetime.fromisoformat(ts), int(shipment_id)


def offset_page(conn, since, page, size):
    # original paging, kept for SYNC_CURSOR=offset
    return conn.execute(
        f"SELECT {COLUMNS} FROM shipments WHERE updated_at >= %s "
        "ORDER BY updated_at LIMIT %s OFFSET %s",
        (since, size, (page - 1) * size),
    ).fetchall()


def stable_offset_page(conn, since, page, size):
    # page= requests while keyset is on: same pages, but a stable order
    return conn.execute(
        f"SELECT {COLUMNS} FROM shipments WHERE updated_at >= %s "
        "ORDER BY updated_at, id LIMIT %s OFFSET %s",
        (since, size, (page - 1) * size),
    ).fetchall()


# don't enable until the index exists.
# keyset_page needs ix_shipments_sync (updated_at, id), migration 004. Without it
# every page is a full scan + sort of shipments (2.3M rows in prod).
def keyset_page(conn, after_ts, after_id, size):
    return conn.execute(
        f"SELECT {COLUMNS} FROM shipments WHERE (updated_at, id) > (%s, %s) "
        "ORDER BY updated_at, id LIMIT %s",
        (after_ts, after_id, size),
    ).fetchall()
