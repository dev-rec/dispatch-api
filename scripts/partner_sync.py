"""Replay Larkspan's nightly sync against the running API and compare their copy with ours.

    make sync            (needs the API running: Run > 'Dispatch API', or make api)

It pulls /v1/shipments/changes from the start of last night's window, following
the API's `next` link page by page, the way the partner's job does. After page 6
it applies 60 fixed courier updates directly in the database, the mid-sync churn
we see every night. At the end every shipment changed since the window start
must be in the partner copy (else: missing) with the latest updated_at (else: stale).
"""
import sys
from datetime import datetime
from pathlib import Path

import httpx
import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dispatch import config  # noqa: E402

API = "http://localhost:8000"
SINCE = datetime.fromisoformat("2026-11-25T18:00:00+01:00")  # last night's window opens
UPDATE_AFTER_PAGE = 6
MID_SYNC_UPDATES = 60


def mid_sync_updates(conn):
    # the same 60 shipments every run: every 80th of last night's 4,800 changes
    step = conn.execute("SELECT max(id) FROM shipments").fetchone()[0] // 4890
    ids = [1 + k * step for k in range(0, 4800, 80)]
    conn.execute(
        "UPDATE shipments SET status = 'out_for_delivery', scan_count = scan_count + 1, "
        "updated_at = clock_timestamp() WHERE id = ANY(%s)", (ids,))
    return len(ids)


def main():
    copy, pages, received = {}, 0, 0
    url = f"/v1/shipments/changes?since={SINCE.isoformat().replace('+', '%2B')}"
    mode = "?"
    with httpx.Client(base_url=API, timeout=120) as client, \
            psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
        while url:
            body = client.get(url).raise_for_status().json()
            mode = body["mode"]
            pages += 1
            for row in body["data"]:
                copy[row["id"]] = datetime.fromisoformat(row["updated_at"])
                received += 1
            if pages == UPDATE_AFTER_PAGE:
                mid_sync_updates(conn)
            url = body["next"]
        truth = dict(conn.execute(
            "SELECT id, updated_at FROM shipments WHERE updated_at >= %s", (SINCE,)).fetchall())

    missing = [i for i in truth if i not in copy]
    stale = [i for i in truth if i in copy and copy[i] != truth[i]]
    ok = not missing and not stale
    print(f"mode {mode} · pages {pages} · rows received {received:,} · "
          f"{MID_SYNC_UPDATES} mid-sync updates after page {UPDATE_AFTER_PAGE}")
    print(f"partner copy vs database (changed since {SINCE:%d %b %H:%M}): "
          f"{len(truth):,} shipments · missing {len(missing)} · stale {len(stale)} · {'PASS' if ok else 'FAIL'}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
