# Migrations

Files in `migrations/` run in name order with `make migrate` (`python -m dispatch.migrate`).
Every applied file is recorded in `schema_migrations`, so it only runs once.

## One transaction per file (the default)

The runner hands each file to psql with `--single-transaction`. If any statement
fails, the whole file rolls back and nothing is recorded.

## The no-transaction header

Some statements refuse to run inside a transaction block, for example
`CREATE INDEX CONCURRENTLY`, `DROP INDEX CONCURRENTLY` and `VACUUM`.
For those files, make this the very first line:

```sql
-- migrate: no-transaction
```

The runner then runs the file without the wrapper, so each statement commits on its
own. If the second statement fails, the first one stays done. Write these files so
they can safely run again.

Added in March for a one-off backfill. Nothing in the repo uses it right now.

## Down files

`NNN_name.down.sql` undoes `NNN_name.sql` (see `003_courier_scans.down.sql`).
The runner never applies down files on the way up. Apply one with:

```
python -m dispatch.migrate --down NNN_name
```

The same header rule applies to down files.

## Re-applying one file on staging

`python -m dispatch.migrate --only NNN_name` runs one file again even if it is
recorded. It exists for staging rehearsals (`docs/rollout-trials.md`); never use it
against production.
