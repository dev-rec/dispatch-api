"""Nightly hub close (line-haul): every parcel scanned in at a hub tonight goes onto
the night trunk, and finance bills the trunk from the closing it posts to the ledger.

Called by the ops scheduler for each hub between 01:30 and 02:30, with the ledger
export as `export`. The export runs inside the transaction on purpose, see FIN-118.
Each closing gets its own close_batch id, which the ledger post carries (FIN-131).
"""
import time
import uuid

# statement_timeout for the close, and the job's own deadline: past it the job
# rolls back and retries the hub later, rather than commit a late closing
TIMEOUT_S = 60


class ReconcileTimeout(Exception):
    pass


def reconcile_hub(conn, hub, since, export=None):
    t0 = time.monotonic()
    batch = uuid.uuid4()
    with conn.transaction():
        conn.execute(f"SET LOCAL statement_timeout = '{TIMEOUT_S}s'")
        rows = conn.execute(
            "UPDATE shipments SET status = 'in_transit', close_batch = %s, updated_at = now() "
            "WHERE dest_hub = %s AND status = 'at_hub' AND last_scan_at >= %s RETURNING id",
            (batch, hub, since),
        ).fetchall()
        ids = [r[0] for r in rows]
        if export:
            export(ids)  # the ledger post: both commit together or not at all
        if time.monotonic() - t0 > TIMEOUT_S:
            raise ReconcileTimeout(f"{hub}: closing took over {TIMEOUT_S} s, rolled back")
    return ids
