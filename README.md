# dispatch-api

Corran Freight's dispatch API: courier scanner webhook, shipment tracking and the
nightly partner sync for Larkspan Warehousing. FastAPI, psycopg 3, Postgres 16.

```
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
make up                                  # Postgres 16 in Docker (dispatch-db, port 5434)
make restore SQL="path/to/staging.sql"   # staging rebuild script from ops
make migrate
make api                                 # or the "Dispatch API" run configuration
make test
```

Settings live in `.env` (no secrets). `SYNC_CURSOR` picks the partner sync paging,
see `dispatch/sync.py`.

- Migrations and the no-transaction header: `docs/migrations.md`
- Rehearsing a migration under write load before production: `docs/rollout-trials.md`
- Partner sync check: `make sync` (API must be running)
- Larkspan's contract and the two-night replay: `docs/partner-sync.md`
- Merge gate (draft, CR-2026-0430): `make gate`, the same checks CI runs, see `scripts/gate.py`
