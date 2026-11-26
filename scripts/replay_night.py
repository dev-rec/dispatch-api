"""Replay two nights of Larkspan's sync with the IBD-RING hub close running (staging only).

    make replay L=baseline   # one seeded run, appends a row to replay-runs.csv
    make reconcile-hold      # keep the IBD-RING close open for 45 s (pgAdmin, Docker logs)
    make backfill            # one read-only pull for Larkspan from the stale run's window

A run, the same every time for a given seed (the run number):
  1. stages last night again on the current clock: 4,800 changes over six hours,
     1,100 of them parcels sitting at IBD-RING (status at_hub)
  2. night 1: the IBD-RING close starts (reconcile.reconcile_hub, one transaction) and
     stays open, as it does while the ledger export runs. 60 courier scans commit after it.
     Larkspan's sync (dispatch/larkspan.py) pulls the real endpoint in-process; once its
     cursor is past the close's updated_at, the close commits (a barrier, not a sleep)
  3. night 2: 4,800 new changes, then Larkspan pulls again from its newest updated_at
  4. compares Larkspan's copy with the database for everything changed since the window
     opened: stale (older version), missing (never received), re-sent (rows they already
     held, same version) and the sync page query p95

Limits (ticket LRK-2291 and the operations limits): 0 stale, 0 missing after night 2,
re-sent rows at most 5% of a night's feed (Larkspan's duplicate alert), page p95 <= 20 ms.
"""
import csv
import json
import math
import random
import sys
import threading
import time
import warnings
from datetime import datetime, timedelta
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dispatch import config, larkspan, reconcile, scans, sync  # noqa: E402

HUB = "IBD-RING"
NIGHT_ROWS = 4800
HUB_ROWS = 1100
COURIER_SCANS = 60
STEP = 416                                   # spreads the ids over the 2M-row table
NIGHT1_IDS = [1 + k * STEP for k in range(NIGHT_ROWS)]
HUB_IDS = NIGHT1_IDS[1::4][:HUB_ROWS]
NIGHT2_IDS = [209 + k * STEP for k in range(NIGHT_ROWS)]
OTHER_HUBS = ["LOS-APAPA", "LOS-IKEJA", "ABV-IDU", "PHC-TRANS", "KAN-BOMPAI", "ENU-EMENE"]
OTHER_STATUS = ["in_transit", "out_for_delivery", "delivered", "picked_up"]
WINDOW = timedelta(hours=6)
RESEND_LIMIT_PCT = 5.0
PAGE_P95_LIMIT_MS = 20
BARRIER_TIMEOUT_S = 20
LOG = ROOT / "replay-runs.csv"
STALE_COPY = ROOT / "replay-partner-copy.json"
FIELDS = ["run", "run_at", "label", "seed", "overlap_s", "night1_rows", "night2_rows", "stale",
          "missing", "resent_rows", "resent_pct", "page_p95_ms", "verdict"]

page_ms = []
_keyset_page = sync.keyset_page


def _timed_keyset_page(*a, **kw):
    t0 = time.perf_counter()
    try:
        return _keyset_page(*a, **kw)
    finally:
        page_ms.append((time.perf_counter() - t0) * 1000)


sync.keyset_page = _timed_keyset_page        # time the page query itself, not the JSON


def connect():
    return psycopg.connect(config.DATABASE_URL, autocommit=True)


def stage(conn, rng):
    """Last night again, ending 90 s ago. Returns the window start."""
    if conn.execute("SELECT max(id) FROM shipments").fetchone()[0] < NIGHT2_IDS[-1]:
        sys.exit("staging has fewer than 2,000,000 shipments: run make restore first")
    now = conn.execute("SELECT now()").fetchone()[0]
    start = now - WINDOW
    span = (WINDOW - timedelta(seconds=90)).total_seconds()
    hub = set(HUB_IDS)
    ts = [start + timedelta(seconds=span * k / NIGHT_ROWS + rng.uniform(0, 2)) for k in range(NIGHT_ROWS)]
    status = ["at_hub" if i in hub else OTHER_STATUS[k % 4] for k, i in enumerate(NIGHT1_IDS)]
    dest = [HUB if i in hub else OTHER_HUBS[k % 6] for k, i in enumerate(NIGHT1_IDS)]
    conn.execute(
        "UPDATE shipments s SET status = v.st, dest_hub = v.hub, updated_at = v.ts, last_scan_at = v.ts "
        "FROM unnest(%s::bigint[], %s::text[], %s::text[], %s::timestamptz[]) AS v(id, st, hub, ts) "
        "WHERE s.id = v.id", (NIGHT1_IDS, status, dest, ts))
    parked = [datetime.fromisoformat("2026-10-01T12:00:00+01:00") + timedelta(seconds=k) for k in range(NIGHT_ROWS)]
    conn.execute(
        "UPDATE shipments s SET status = 'at_hub', updated_at = v.ts, last_scan_at = v.ts "
        "FROM unnest(%s::bigint[], %s::timestamptz[]) AS v(id, ts) WHERE s.id = v.id", (NIGHT2_IDS, parked))
    return start


def client():
    warnings.filterwarnings("ignore", message="Using .httpx. with .starlette.testclient")
    from fastapi.testclient import TestClient
    from dispatch import app as app_module
    return TestClient(app_module.app)


def fmt(ts):
    return ts.strftime("%H:%M:%S.%f")


def p95(values):
    v = sorted(values)
    return v[math.ceil(0.95 * len(v)) - 1] if v else 0.0


def run(label):
    run_no = 1
    if LOG.exists():
        with LOG.open() as fh:
            run_no = sum(1 for _ in csv.DictReader(fh)) + 1
    seed = run_no
    rng = random.Random(seed)
    overlap = getattr(config, "SYNC_OVERLAP_SECONDS", 0)
    with connect() as conn:
        total = conn.execute("SELECT count(*) FROM shipments").fetchone()[0]
        print(f"replay run {run_no} ({label}): seed {seed}, SYNC_CURSOR {config.SYNC_CURSOR}, "
              f"SYNC_OVERLAP_SECONDS {overlap}, {total:,} shipments", flush=True)
        start = stage(conn, rng)
    print(f"  staged last night: {NIGHT_ROWS:,} changes since {fmt(start)}, {HUB_ROWS:,} parcels at {HUB}", flush=True)

    opened, passed, state = threading.Event(), threading.Event(), {}

    def close_hub():
        with connect() as conn:
            def export(ids):
                state["ts"] = conn.execute(
                    "SELECT max(updated_at) FROM shipments WHERE id = ANY(%s)", (ids,)).fetchone()[0]
                state["n"] = len(ids)
                opened.set()
                if not passed.wait(BARRIER_TIMEOUT_S):
                    raise RuntimeError("barrier timed out: the sync never passed the close")
            try:
                reconcile.reconcile_hub(conn, HUB, start, export=export)
                state["committed"] = conn.execute("SELECT clock_timestamp()").fetchone()[0]
            except Exception as e:  # noqa: BLE001
                state["error"] = e
                opened.set()

    t = threading.Thread(target=close_hub)
    t.start()
    opened.wait()
    if "error" in state:
        sys.exit(f"hub close failed: {state['error']}")
    print(f"  night 1: {HUB} close open, {state['n']:,} shipments, updated_at {fmt(state['ts'])} (not committed)", flush=True)
    others = [i for i in NIGHT1_IDS if i not in set(HUB_IDS)]
    with connect() as conn:
        for sid in rng.sample(others, COURIER_SCANS):
            scans.record_scan(conn, sid, 100 + rng.randint(0, 899), rng.choice(OTHER_HUBS), "out_for_delivery")
    print(f"  night 1: {COURIER_SCANS} courier scans committed after it; Larkspan sync running ...", flush=True)

    api = client()
    pages = {"n": 0, "passed": None}

    def watch(rows):
        pages["n"] += 1
        if pages["passed"] is None and any(ts > state["ts"] for _, ts in rows):
            pages["passed"] = pages["n"]
            passed.set()

    night1 = larkspan.pull(api, start.isoformat(), on_page=watch)
    passed.set()
    t.join()
    if "error" in state:
        sys.exit(f"hub close failed: {state['error']}")
    lag = (state["committed"] - state["ts"]).total_seconds()
    print(f"  night 1: {pages['n']} pages, {len(night1):,} rows; cursor passed the close on page {pages['passed']}; "
          f"close committed {lag:.2f} s after its updated_at", flush=True)

    with connect() as conn:
        conn.execute("UPDATE shipments SET status = 'delivered', updated_at = clock_timestamp(), "
                     "last_scan_at = clock_timestamp() WHERE id = ANY(%s)", (NIGHT2_IDS,))
    held, copy = dict(night1), dict(night1)
    since2 = larkspan.high_water(night1)
    feed = {"rows": 0, "resent": 0}

    def count(rows):
        feed["rows"] += len(rows)
        feed["resent"] += sum(1 for i, ts in rows if held.get(i) == ts)

    print(f"  night 2: {NIGHT_ROWS:,} new changes; Larkspan pulls from its newest updated_at {since2[11:26]} ...", flush=True)
    copy.update(larkspan.pull(api, since2, on_page=count))
    resent_pct = 100.0 * feed["resent"] / max(feed["rows"], 1)
    print(f"  night 2: {feed['rows']:,} rows, {feed['resent']:,} of them re-sent", flush=True)

    with connect() as conn:
        truth = dict(conn.execute("SELECT id, updated_at FROM shipments WHERE updated_at >= %s", (start,)).fetchall())
    stale = [i for i in truth if i in copy and copy[i] != truth[i]]
    missing = [i for i in truth if i not in copy]
    page_p95 = p95(page_ms)
    ok = {"stale": not stale and not missing, "resent": resent_pct <= RESEND_LIMIT_PCT,
          "p95": page_p95 <= PAGE_P95_LIMIT_MS}
    verdict = "PASS" if all(ok.values()) else "FAIL"
    pf = lambda k: "PASS" if ok[k] else "FAIL"  # noqa: E731

    print("-" * 66)
    print(f"stale {len(stale):,} · missing {len(missing):,} · re-sent {resent_pct:.1f}% · page_p95_ms {page_p95:.1f}")
    print(f"  stale after night 2  {len(stale):6,}     limit 0      {pf('stale')}")
    print(f"  re-sent rows         {resent_pct:6.1f} %   limit 5 %    {pf('resent')}")
    print(f"  page p95             {page_p95:6.1f} ms  limit 20 ms  {pf('p95')}")
    if stale:
        hub_stale = sum(1 for i in stale if i in set(HUB_IDS))
        print(f"  {hub_stale:,} of the stale rows are {HUB} parcels: Larkspan still shows them at_hub")
        STALE_COPY.write_text(json.dumps({"run": run_no, "since": start.isoformat(),
                                          "copy": {str(i): ts.isoformat() for i, ts in copy.items()}}))

    new = not LOG.exists()
    with LOG.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow({"run": run_no, "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "label": label, "seed": seed, "overlap_s": overlap, "night1_rows": len(night1),
                    "night2_rows": feed["rows"], "stale": len(stale), "missing": len(missing),
                    "resent_rows": feed["resent"], "resent_pct": f"{resent_pct:.1f}",
                    "page_p95_ms": f"{page_p95:.1f}", "verdict": verdict})
    print(f"  verdict {verdict}   (row {run_no} added to replay-runs.csv)")


def hold(seconds):
    with connect() as conn:
        start = stage(conn, random.Random(0))
    state, opened = {}, threading.Event()

    def close_hub():
        with connect() as conn:
            def export(ids):
                state["n"] = len(ids)
                state["pid"] = conn.info.backend_pid
                opened.set()
                for left in range(seconds, 0, -5):
                    print(f"  ledger export running ... {left} s left", flush=True)
                    time.sleep(min(5, left))
            reconcile.reconcile_hub(conn, HUB, start, export=export)
            state["committed"] = conn.execute("SELECT clock_timestamp()").fetchone()[0]

    def courier():
        with connect() as conn:
            t0 = time.perf_counter()
            scans.record_scan(conn, HUB_IDS[0], 311, HUB, "in_transit")
            state["scan_wait"] = time.perf_counter() - t0

    t = threading.Thread(target=close_hub)
    t.start()
    opened.wait()
    with connect() as conn:
        state["xact"] = conn.execute("SELECT xact_start FROM pg_stat_activity WHERE pid = %s",
                                     (state["pid"],)).fetchone()[0]
    print(f"{HUB} close open: {state['n']:,} shipments, transaction started {state['xact']} "
          f"(database clock), holding {seconds} s", flush=True)
    time.sleep(2)
    print(f"  a courier scans shipment {HUB_IDS[0]} at {HUB} (one of the parcels in the close)", flush=True)
    c = threading.Thread(target=courier)
    c.start()
    t.join()
    c.join()
    lag = (state["committed"] - state["xact"]).total_seconds()
    print(f"close committed {lag:.1f} s after its transaction started; every row carries the start time")
    print(f"the courier scan of {HUB_IDS[0]} waited {state['scan_wait']:.1f} s for the close, then committed "
          f"with its own start time")


def backfill():
    if not STALE_COPY.exists():
        sys.exit("no stale run saved yet: run make replay on the old code first")
    saved = json.loads(STALE_COPY.read_text())
    copy = {int(i): datetime.fromisoformat(ts) for i, ts in saved["copy"].items()}
    hub = set(HUB_IDS)
    snap = "SELECT count(*), max(updated_at) FROM shipments"
    with connect() as conn:
        before = conn.execute(snap).fetchone()
        truth = dict(conn.execute("SELECT id, updated_at FROM shipments WHERE id = ANY(%s)", (HUB_IDS,)).fetchall())
    stale_before = sum(1 for i in hub if copy.get(i) != truth[i])
    print(f"backfill rehearsal: Larkspan's copy from replay run {saved['run']}, "
          f"{stale_before:,} {HUB} parcels stale in it", flush=True)
    print(f"  shipments before: {before[0]:,} rows, newest updated_at {before[1]}", flush=True)
    print(f"  one pull from {saved['since'][11:19]}, the start of that run's window, read only ...", flush=True)
    got = larkspan.pull(client(), saved["since"])
    copy.update(got)
    with connect() as conn:
        after = conn.execute(snap).fetchone()
        truth = dict(conn.execute("SELECT id, updated_at FROM shipments WHERE id = ANY(%s)", (HUB_IDS,)).fetchall())
    stale_after = sum(1 for i in hub if copy.get(i) != truth[i])
    same = tuple(before) == tuple(after)
    print(f"  pulled {len(got):,} rows (one-off, agreed with Larkspan; not a nightly feed)")
    print(f"  shipments after:  {after[0]:,} rows, newest updated_at {after[1]}  "
          f"({'unchanged: nothing written' if same else 'CHANGED'})")
    print(f"  stale {HUB} parcels in Larkspan's copy: {stale_before:,} -> {stale_after:,}   "
          f"{'PASS' if stale_after == 0 and same else 'FAIL'}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--hold"]:
        hold(int(args[1]) if len(args) > 1 else 45)
    elif args[:1] == ["--backfill"]:
        backfill()
    else:
        run(args[0] if args else "-")
