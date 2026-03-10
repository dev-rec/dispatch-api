"""Courier scanner webhook: one scan = one courier_scans row + the shipment's new status.

The scanner app gives the webhook 200 ms before it shows the courier a retry
spinner, so keep this short: one insert, one single-row update, one commit.
"""


def record_scan(conn, shipment_id, courier_id, hub, status):
    with conn.transaction():
        conn.execute(
            "INSERT INTO courier_scans (shipment_id, courier_id, hub, status) "
            "VALUES (%s, %s, %s, %s)",
            (shipment_id, courier_id, hub, status),
        )
        cur = conn.execute(
            "UPDATE shipments SET status = %s, courier_id = %s, scan_count = scan_count + 1, "
            "last_scan_at = now(), updated_at = now() WHERE id = %s",
            (status, courier_id, shipment_id),
        )
        return cur.rowcount == 1
