"""Migration linter for the merge gate (scripts/gate.py runs it on new or changed migrations).

    python scripts/lint_migrations.py migrations/005_x.sql [more files]

It looks for statements we know lock the live shipments table. It complements the rollout
trial, it doesn't replace it: some tables (courier_scans) are small on staging and huge in
production, so a trial there looks instant while production would lock for minutes.
Exit code 1 if any file breaks a rule.
"""
import re
import sys
from pathlib import Path

RULES = [
    (r"\bCREATE\s+(UNIQUE\s+)?INDEX\s+(?!\s|CONCURRENTLY)", "plain CREATE INDEX blocks writes for the whole build: use CONCURRENTLY in a no-transaction file"),
    (r"\bDROP\s+INDEX\s+(?!\s|CONCURRENTLY)", "plain DROP INDEX waits for an exclusive lock: use DROP INDEX CONCURRENTLY"),
    (r"CONCURRENTLY\s+IF\s+NOT\s+EXISTS", "IF NOT EXISTS silently skips an invalid index"),
    (r"\A(?!-- migrate: no-transaction).*CONCURRENTLY", "CONCURRENTLY needs the header")
]


def lint(path):
    text = Path(path).read_text()
    found = []
    for pattern, message in RULES:
        for m in re.finditer(pattern, text, re.I | re.S):
            line = text.count("\n", 0, m.start()) + 1
            found.append(f"{Path(path).name}:{line}: {message}")
    return found


def main(paths):
    problems = [p for path in paths for p in lint(path)]
    for p in problems:
        print(f"  {p}")
    print(f"lint: {len(paths)} file(s), {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
