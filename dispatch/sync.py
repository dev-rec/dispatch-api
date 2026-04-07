"""Partner sync: GET /v1/shipments/changes (Larkspan pulls this every night)."""

COLUMNS = "id, tracking_no, partner_id, status, origin_hub, dest_hub, updated_at"


def offset_page(conn, since, page, size):
    return conn.execute(
        f"SELECT {COLUMNS} FROM shipments WHERE updated_at >= %s "
        "ORDER BY updated_at LIMIT %s OFFSET %s",
        (since, size, (page - 1) * size),
    ).fetchall()
