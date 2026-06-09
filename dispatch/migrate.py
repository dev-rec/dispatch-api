"""Apply migrations/NNN_*.sql in order. See docs/migrations.md.

    python -m dispatch.migrate                      # apply pending files
    python -m dispatch.migrate --test               # same, on dispatch_test
    python -m dispatch.migrate --only 004_sync_index  # re-apply one file (staging rehearsals only)
    python -m dispatch.migrate --down 004_sync_index  # apply 004_sync_index.down.sql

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


def _find(name):
    matches = [f for f in up_files() if f.stem == name or f.stem.startswith(name + "_")]
    if len(matches) != 1:
        sys.exit(f"no single migration matches {name!r}")
    return matches[0]


def main(argv):
    url = config.TEST_DATABASE_URL if "--test" in argv else config.DATABASE_URL
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version text PRIMARY KEY, applied_at timestamptz DEFAULT now())"
        )
        done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}

    if "--only" in argv:
        f = _find(argv[argv.index("--only") + 1])
        _run(url, f, f.stem)
        return
    if "--down" in argv:
        f = _find(argv[argv.index("--down") + 1])
        down = f.with_name(f.stem + ".down.sql")
        if not down.exists():
            sys.exit(f"{down.name} not found")
        _run(url, down, f.stem, applied=False)
        return

    for f in up_files():
        if f.stem not in done:
            _run(url, f, f.stem)


if __name__ == "__main__":
    main(sys.argv[1:])
