"""Rollout rehearsal on staging: apply one migration under courier write load and time it.

    make trial M=none        # baseline: write load + page timing, no migration
    make trial M=004         # migrations/004_*.sql through the real runner
    make trial-down M=004    # migrations/004_*.down.sql through the real runner

What it does (same every run, fixed seed):
  1. starts 4 courier-writer threads doing the scanner webhook's write
     (dispatch.scans.record_scan: one insert + one single-row update per scan)
  2. after 1 s of warm-up, runs the migration with `python -m dispatch.migrate`
  3. keeps writing for another 1.5 s, then stops the writers
  4. times 40 keyset sync page queries at fixed cursor positions
  5. prints build_s, writes, max_write_wait_ms, page_p95_ms and a verdict,
     and appends one row to rollout-trials.csv

Limits come from the operations change request: no write may wait more than
200 ms (including the rollback), and the sync page query needs p95 <= 20 ms.
A failed migration exits before timing and writes no row.
"""
import csv
import math
import random
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dispatch import config, scans, sync  # noqa: E402

WRITE_WAIT_LIMIT_MS = 200
PAGE_P95_LIMIT_MS = 20
WRITERS = 4
SEED = 20261112
WARMUP_S = 1.0
TAIL_S = 1.5
PAGE_QUERIES = 40
LOG = ROOT / "rollout-trials.csv"
FIELDS = ["trial", "run_at", "migration", "direction", "statements", "build_s", "writes",
          "max_write_wait_ms", "page_p95_ms", "verdict"]
HUBS = ["LOS-APAPA", "LOS-IKEJA", "IBD-RING", "ABV-IDU", "PHC-TRANS"]
STATUSES = ["picked_up", "at_hub", "in_transit", "out_for_delivery", "delivered"]


def summarise(file):
    """'DROP INDEX IF EXISTS + CREATE INDEX (one transaction)' etc., for the log."""
    text = file.read_text()
    first = text.splitlines()[0].strip() if text else ""
    body = "\n".join(l for l in text.splitlines() if not l.strip().startswith("--"))
    parts = []
    for stmt in (s.strip() for s in body.split(";")):
        if not stmt:
            continue
        m = re.match(r"(DROP|CREATE)\s+(UNIQUE\s+)?INDEX(\s+CONCURRENTLY)?(\s+IF\s+(NOT\s+)?EXISTS)?",
                     stmt, re.I)
        words = m.group(0) if m else " ".join(stmt.split()[:2])
        parts.append(" ".join(words.upper().split()))
    tx = "no-transaction" if re.match(r"^--\s*migrate:\s*no-transaction\s*$", first) else "one transaction"
    return f"{' + '.join(parts)} ({tx})"


def writer(n, stop, max_id, results):
    rng = random.Random(SEED + n)
    lat = []
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
        while not stop.is_set():
            sid = rng.randint(1, max_id)
            t0 = time.perf_counter()
            scans.record_scan(conn, sid, 100 + rng.randint(0, 899), rng.choice(HUBS), rng.choice(STATUSES))
            lat.append((time.perf_counter() - t0) * 1000)
            time.sleep(0.004)
    results[n] = lat


def page_p95(conn):
    start = datetime(2025, 5, 1, tzinfo=timezone(timedelta(hours=1)))
    times = []
    for i in range(PAGE_QUERIES):
        t0 = time.perf_counter()
        sync.keyset_page(conn, start + timedelta(days=14 * i), 0, config.PAGE_SIZE)
        times.append((time.perf_counter() - t0) * 1000)
    times.sort()
    return times[math.ceil(0.95 * len(times)) - 1]


def main(argv):
    if not argv:
        sys.exit("usage: rollout_trial.py none|NNN [--down]")
    target, down = argv[0], "--down" in argv
    mig = None
    if target != "none":
        found = [f for f in sorted((ROOT / "migrations").glob(f"{target}*.sql"))
                 if f.name.endswith(".down.sql") == down]
        if len(found) != 1:
            sys.exit(f"no single {'down ' if down else ''}migration matches {target!r}")
        mig = found[0]
        up_name = mig.name.replace(".down.sql", ".sql")
        stem = up_name[:-4]

    with psycopg.connect(config.DATABASE_URL, autocommit=True, row_factory=dict_row) as conn:
        rows = conn.execute("SELECT count(*) AS n, max(id) AS m FROM shipments").fetchone()
    trial_no = 1
    if LOG.exists():
        with LOG.open() as fh:
            trial_no = sum(1 for _ in csv.DictReader(fh)) + 1
    label = "no migration (baseline)" if mig is None else f"{mig.name} ({'down' if down else 'up'})"
    print(f"rollout trial {trial_no}: {label}, {WRITERS} courier writers, {rows['n']:,} shipments", flush=True)

    stop, results = threading.Event(), {}
    threads = [threading.Thread(target=writer, args=(i, stop, rows["m"], results)) for i in range(WRITERS)]
    for t in threads:
        t.start()
    time.sleep(WARMUP_S)
    build_s = 0.0
    if mig is not None:
        cmd = [sys.executable, "-m", "dispatch.migrate", "--down" if down else "--only", stem]
        t0 = time.perf_counter()
        rc = subprocess.run(cmd, cwd=ROOT).returncode
        build_s = time.perf_counter() - t0
        if rc != 0:
            stop.set()
            for t in threads:
                t.join()
            print("\nmigration failed: nothing timed, no row written to rollout-trials.csv", flush=True)
            sys.exit(1)
    time.sleep(TAIL_S)
    stop.set()
    for t in threads:
        t.join()
    lat = [x for v in results.values() for x in v]
    max_wait = max(lat)

    print(f"  timing {PAGE_QUERIES} sync page queries ...", flush=True)
    with psycopg.connect(config.DATABASE_URL, autocommit=True, row_factory=dict_row) as conn:
        p95 = page_p95(conn)

    write_ok = max_wait <= WRITE_WAIT_LIMIT_MS
    page_ok = p95 <= PAGE_P95_LIMIT_MS
    verdict = "PASS" if (write_ok and (page_ok or down)) else "FAIL"

    print("-" * 66)
    print(f"build_s {build_s:.2f} · writes {len(lat):,} · max_write_wait_ms {max_wait:.0f} · page_p95_ms {p95:.1f}")
    print(f"  max write wait {max_wait:7.0f} ms   limit {WRITE_WAIT_LIMIT_MS} ms   {'PASS' if write_ok else 'FAIL'}")
    if down:
        print(f"  page p95       {p95:7.1f} ms   not checked on the way down (the flag must be off first)")
    else:
        print(f"  page p95       {p95:7.1f} ms   limit {PAGE_P95_LIMIT_MS} ms    {'PASS' if page_ok else 'FAIL'}")

    new = not LOG.exists()
    with LOG.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow({
            "trial": trial_no,
            "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "migration": "none" if mig is None else up_name,
            "direction": "-" if mig is None else ("down" if down else "up"),
            "statements": "-" if mig is None else summarise(mig),
            "build_s": f"{build_s:.2f}",
            "writes": len(lat),
            "max_write_wait_ms": f"{max_wait:.0f}",
            "page_p95_ms": f"{p95:.1f}",
            "verdict": verdict,
        })
    print(f"  verdict {verdict}   (row {trial_no} added to rollout-trials.csv)")


if __name__ == "__main__":
    main(sys.argv[1:])
