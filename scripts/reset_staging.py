"""Put staging back to the production state between rollout trials.

    make reset-staging

Production (and the staging rebuild script) has the leftover of the cancelled
12 Nov console attempt on shipments. This drops whatever ix_shipments_sync is
there now, marks 004 as pending again, and recreates that leftover the same way
it happened: CREATE INDEX CONCURRENTLY cut off by a statement timeout.

Staging only. It uses a plain DROP INDEX and refuses to run against anything
that isn't localhost.
"""
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dispatch import config  # noqa: E402

VALID = ("SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
         "WHERE c.relname = 'ix_shipments_sync'")


def main():
    if urlparse(config.DATABASE_URL).hostname not in ("localhost", "127.0.0.1"):
        sys.exit("reset_staging only runs against a local staging database")
    t0 = time.perf_counter()
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
        conn.execute("DELETE FROM schema_migrations WHERE version LIKE '004\\_%'")
        for timeout_ms in (300, 200, 120, 60):
            conn.execute("DROP INDEX IF EXISTS ix_shipments_sync")
            conn.execute(f"SET statement_timeout = '{timeout_ms}ms'")
            try:
                conn.execute("CREATE INDEX CONCURRENTLY ix_shipments_sync ON shipments (updated_at, id)")
            except psycopg.errors.QueryCanceled:
                pass
            conn.execute("RESET statement_timeout")
            row = conn.execute(VALID).fetchone()
            if row is not None and row[0] is False:
                break
        else:
            sys.exit("could not recreate the cancelled-attempt leftover; rerun make restore")
    print(f"staging reset in {time.perf_counter() - t0:.1f} s: 004 pending again, "
          "ix_shipments_sync back as the cancelled 12 Nov attempt left it")


if __name__ == "__main__":
    main()
