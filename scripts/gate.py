"""Merge gate: what every change to main has to pass. CI runs it (.github/workflows/gate.yml).
Run it on your laptop before you push:

    make gate               # staging copy at the staging script's default size
    ROWS=200000 make gate   # the size CI restores, see gate.yml

1. rebuilds the staging copy from ci/staging.sql (the ops staging rebuild script)
2. lints the migrations added or changed against the base branch (scripts/lint_migrations.py)
3. rollout trial for each of those migrations, under courier write load (scripts/rollout_trial.py)
4. canaries: known-bad changes from our own history. Each one must still FAIL its check,
   otherwise the gate can no longer see that kind of change and the gate fails
5. a fresh staging copy with the changed migrations applied, for the replay canaries
6. the test suite on an empty test database

One row per check goes into gate-runs.csv. Exit code 1 if anything fails.
Afterwards staging holds main plus this change, migrated, ready for `make replay`.
"""
import csv
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGING = ROOT / "ci" / "staging.sql"
LOG = ROOT / "gate-runs.csv"
FIELDS = ["run", "run_at", "ref", "staging_rows", "check", "target", "measured", "verdict", "result"]
PY = sys.executable

# A canary is ("trial", migration file or git revision:path) or ("replay", "SETTING=value").
# "trial" swaps the file in for the migration with the same number and runs the rollout trial;
# "replay" runs the two-night replay with that setting. Every canary must come out FAIL.
CANARIES = [
    ("trial", "645b285:migration/004_sync_index.sql"),
    ("trial", "canaries/004_if_not_exists.sql"),
    ("replay", "SYNC_OVERLAP_SECONDS=0"),
]


def sh(*cmd, env=None):
    return subprocess.run(cmd, cwd=ROOT, env={**os.environ, **(env or {})},
                          capture_output=True, text=True)


def last_row(path):
    if not path.exists():
        return None
    with path.open() as fh:
        rows = list(csv.DictReader(fh))
    return rows[-1] if rows else None


def base_ref():
    if os.environ.get("GITHUB_BASE_REF"):
        return "origin/" + os.environ["GITHUB_BASE_REF"]
    return os.environ.get("GATE_BASE", "main")


def changed_migrations():
    base = base_ref()
    diff = sh("git", "diff", "--name-only", "--diff-filter=AM", base, "--", "migrations/").stdout.split()
    new = sh("git", "ls-files", "--others", "--exclude-standard", "migrations/").stdout.split()
    return sorted(set(diff + new))


def trial(number):
    before = last_row(ROOT / "rollout-trials.csv")
    r = sh(PY, "scripts/rollout_trial.py", number)
    row = last_row(ROOT / "rollout-trials.csv")
    if r.returncode != 0 or row == before:
        return "migration failed: " + (r.stderr or r.stdout).strip().splitlines()[-1][:60], "FAIL"
    return f"max write wait {row['max_write_wait_ms']} ms, p95 {row['page_p95_ms']} ms", row["verdict"]


def replay(label, env=None):
    before = last_row(ROOT / "replay-runs.csv")
    r = sh(PY, "scripts/replay_night.py", label, env=env)
    row = last_row(ROOT / "replay-runs.csv")
    if row is None or row == before:
        lines = [l for l in (r.stderr or r.stdout).splitlines() if l[:1].isalpha()]
        return "not run: " + (lines[-1] if lines else "no output")[:60], "NOT RUN"
    return f"stale {row['stale']}, re-sent {row['resent_pct']}%, p95 {row['page_p95_ms']} ms", row["verdict"]


def canary_trial(spec):
    if ":" in spec:                                   # git revision:path
        text = sh("git", "show", spec).stdout
        name = Path(spec.split(":", 1)[1]).name
    else:
        text = (ROOT / spec).read_text()
        name = Path(spec).name
    number = name.split("_", 1)[0]
    real = next(f for f in (ROOT / "migrations").glob(f"{number}_*.sql") if not f.name.endswith(".down.sql"))
    keep = real.read_text()
    sh(PY, "scripts/reset_staging.py")                # migration pending again, production's leftover back
    try:
        real.write_text(text)
        return trial(number)
    finally:
        real.write_text(keep)
        sh(PY, "scripts/reset_staging.py")
        sh(PY, "-m", "dispatch.migrate", "--only", real.stem)


def main():
    if not STAGING.exists():
        sys.exit("ci/staging.sql not found: copy the ops staging rebuild script there first")
    run_no = 1
    if LOG.exists():
        with LOG.open() as fh:
            run_no = 1 + len({r["run"] for r in csv.DictReader(fh)})
    ref = sh("git", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    rows = os.environ.get("ROWS", "")
    results = []

    def record(check, target, measured, verdict, canary=False):
        if canary:
            result = "CAUGHT" if verdict == "FAIL" else "NOT CAUGHT"
        else:
            result = "PASS" if verdict == "PASS" else "FAIL"
        results.append(result)
        print(f"  {check:<8} {target:<44} {measured:<46} {result}", flush=True)
        results_rows.append({"run": run_no, "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                             "ref": ref, "staging_rows": rows or "default", "check": check,
                             "target": target, "measured": measured, "verdict": verdict, "result": result})

    results_rows = []
    print(f"gate run {run_no} on {ref}, base {base_ref()}, staging rows {rows or 'default'}", flush=True)
    r = sh("make", "-s", "restore", f"SQL={STAGING}")
    if r.returncode != 0:
        sys.exit("staging restore failed:\n" + r.stderr)
    count = sh("docker", "compose", "exec", "-T", "db", "psql", "-U", "dispatch", "-d", "dispatch",
               "-Atc", "SELECT count(*) FROM shipments").stdout.strip()
    rows = rows or count
    print(f"  staging  {int(count):,} shipments", flush=True)

    changed = changed_migrations()
    if changed:
        r = sh(PY, "scripts/lint_migrations.py", *changed)
        problems = [l.strip() for l in r.stdout.splitlines() if l.startswith("  ")]
        for p in problems:
            print(f"           {p}")
        record("lint", f"{len(changed)} changed migration(s)", f"{len(problems)} problem(s)",
               "PASS" if r.returncode == 0 else "FAIL")
    else:
        record("lint", "no changed migrations", "-", "PASS")

    for kind, spec in CANARIES:
        if kind == "trial":
            measured, verdict = canary_trial(spec)
            record("canary", f"{kind} {spec}"[:44], measured, verdict, canary=True)

    for f in changed:
        if f.endswith(".down.sql"):
            continue
        measured, verdict = trial(Path(f).name.split("_", 1)[0])
        record("trial", Path(f).name, measured, verdict)

    # a fresh copy with this change migrated the normal way: what the replays (and make replay) run on
    sh("make", "-s", "restore", f"SQL={STAGING}")
    sh(PY, "-m", "dispatch.migrate")
    for kind, spec in CANARIES:
        if kind == "replay":
            key, value = spec.split("=", 1)
            measured, verdict = replay("canary", env={key: value})
            record("canary", f"{kind} {spec}"[:44], measured, verdict, canary=True)

    # the tests migrate their own database from 001 up, so start it empty, as on a fresh CI runner
    for stmt in ("DROP DATABASE IF EXISTS dispatch_test WITH (FORCE)", "CREATE DATABASE dispatch_test OWNER dispatch"):
        sh("docker", "compose", "exec", "-T", "db", "psql", "-U", "dispatch", "-d", "dispatch", "-qc", stmt)
    r = sh(PY, "-m", "pytest", "-q")
    tail = (r.stdout.strip().splitlines() or ["no output"])[-1]
    record("tests", "pytest", tail[:46], "PASS" if r.returncode == 0 else "FAIL")

    ok = all(x in ("PASS", "CAUGHT") for x in results)
    record_gate = {"run": run_no, "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                   "ref": ref, "staging_rows": rows, "check": "gate", "target": "-",
                   "measured": f"{len(results)} checks", "verdict": "PASS" if ok else "FAIL",
                   "result": "PASS" if ok else "FAIL"}
    new = not LOG.exists()
    with LOG.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerows(results_rows + [record_gate])
    print(f"GATE {'PASS' if ok else 'FAIL'}   (run {run_no} added to gate-runs.csv)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
