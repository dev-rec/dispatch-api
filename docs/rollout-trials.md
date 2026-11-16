# Rollout trials (staging)

Since the June scanner outage, any migration that touches `shipments` is rehearsed on
the staging copy under courier write load before it goes near production.

```
make trial M=none          # baseline: write load and page timing, no migration
make trial M=004           # apply migrations/004_*.sql through the real runner
make trial-down M=004      # apply migrations/004_*.down.sql the same way
make reset-staging         # back to the production state before the next attempt
```

Each trial starts 4 courier writers (fixed seed, the scanner webhook's own write),
applies the migration after 1 s, keeps writing for 1.5 s more, then times 40 sync page
queries. It prints:

```
build_s · writes · max_write_wait_ms · page_p95_ms · PASS/FAIL
```

and appends one row to `rollout-trials.csv`. A migration that errors writes no row.

Limits (operations change request):

| Check | Limit |
|---|---|
| max write wait (scanner webhook budget) | 200 ms, including the rollback |
| sync page query p95 | 20 ms |

On the way down only the write wait is judged: the page query is expected to be slow
again once the index is gone, which is why the sync flag goes off before a down runs.

`make reset-staging` drops whatever `ix_shipments_sync` exists, marks 004 pending and
recreates production's leftover from the cancelled 12 Nov attempt (about 1 s).
Run it between attempts so every candidate starts from the same state.

Lock waits over 100 ms show up in the db container's log as
`still waiting for RowExclusiveLock on relation ...`.
