"""Apply migrations/NNN_*.sql in order. See docs/migrations.md.

    python -m dispatch.migrate                      # apply pending files
    python -m dispatch.migrate --test               # same, on dispatch_test

Each file runs through psql inside the db container, wrapped in one transaction,
unless its first line is the no-transaction header. Without docker (CI box) it
falls back to a local psql on the same port.
"""
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import psycopg

from dispatch import config

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "migrations"
NO_TX = re.compile(r"^--\s*migrate:\s*no-transaction\s*$")


def no_transaction(file):
    lines = file.read_text().splitlines()
    return bool(lines) and bool(NO_TX.match(lines[0].strip()))


def up_files():
    return [f for f in sorted(MIGRATIONS.glob("*.sql")) if not f.name.endswith(".down.sql")]


def _psql(url, file):
    u = urlparse(url)
    db = u.path.lstrip("/")
    wrap = [] if no_transaction(file) else ["--single-transaction"]
    print(f"{file.name}: {'no-transaction' if not wrap else 'one transaction'}", flush=True)
    if shutil.which("docker") and not os.environ.get("DISPATCH_LOCAL_PSQL"):
        cmd = ["docker", "compose", "exec", "-T", "db", "psql", "-U", u.username,
               "-d", db, "-X", "-v", "ON_ERROR_STOP=1", *wrap, "-f", f"/migrations/{file.name}"]
        env = None
    else:
        cmd = ["psql", "-h", u.hostname, "-p", str(u.port or 5432), "-U", u.username,
               "-d", db, "-X", "-v", "ON_ERROR_STOP=1", *wrap, "-f", str(file)]
        env = {**os.environ, "PGPASSWORD": u.password or ""}
    return subprocess.run(cmd, env=env, cwd=ROOT).returncode


def _record(url, version, applied=True):
    with psycopg.connect(url, autocommit=True) as conn:
        if applied:
            conn.execute("INSERT INTO schema_migrations (version) VALUES (%s) "
                         "ON CONFLICT (version) DO UPDATE SET applied_at = now()", (version,))
        else:
            conn.execute("DELETE FROM schema_migrations WHERE version = %s", (version,))


def _run(url, file, version, applied=True):
    t0 = time.perf_counter()
    rc = _psql(url, file)
    if rc != 0:
        print(f"FAILED {file.name} (psql exit {rc})", flush=True)
        sys.exit(rc)
    _record(url, version, applied)
    print(f"{'applied' if applied else 'rolled back'} {file.name} in {time.perf_counter() - t0:.2f} s", flush=True)


def main(argv):
    url = config.TEST_DATABASE_URL if "--test" in argv else config.DATABASE_URL
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version text PRIMARY KEY, applied_at timestamptz DEFAULT now())"
        )
        done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}

    for f in up_files():
        if f.stem not in done:
            _run(url, f, f.stem)


if __name__ == "__main__":
    main(sys.argv[1:])
