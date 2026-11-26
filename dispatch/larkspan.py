"""Larkspan's nightly job, as their integration guide describes it (ticket LRK-2291).

They follow our `next` links until there is none, upsert every row by shipment id,
and store the newest updated_at they received as the `since` of the next night.
Used by scripts/replay_night.py and the tests, against the real endpoint.
"""
from datetime import datetime


def pull(client, since, on_page=None):
    """One night's sync from `since` (ISO text). Returns {shipment id: updated_at}."""
    copy, url, params = {}, "/v1/shipments/changes", {"since": since}
    while url:
        body = client.get(url, params=params).raise_for_status().json()
        rows = [(r["id"], datetime.fromisoformat(r["updated_at"])) for r in body["data"]]
        copy.update(rows)
        if on_page:
            on_page(rows)
        url, params = body["next"], None
    return copy


def high_water(copy):
    """Larkspan's `since` for the next night: the newest updated_at they hold."""
    return max(copy.values()).isoformat()
