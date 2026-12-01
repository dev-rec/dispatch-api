# Corran Freight dispatch API
M ?= none
L ?= -
SQL ?=
# optional: override the staging row count, e.g. make restore SQL=... ROWS=3000000
ROWS ?=
PSQL ?= docker compose exec -T db psql -U dispatch -d dispatch

.PHONY: up down restore migrate api trial trial-down reset-staging sync replay reconcile-hold backfill gate test

# returns once Postgres is healthy
up:
	docker compose up -d --wait

down:
	docker compose down

# make restore SQL="path/to/staging rebuild.sql"
restore:
	$(PSQL) -q -v ON_ERROR_STOP=1 $(if $(ROWS),-v shipment_rows=$(ROWS)) < "$(SQL)"

migrate:
	python -m dispatch.migrate

api:
	uvicorn dispatch.app:app --port 8000 --workers 1

# rollout rehearsal on staging, see docs/rollout-trials.md
# make trial M=none   (baseline, no migration)
# make trial M=004    (apply migrations/004_*.sql under courier write load)
trial:
	python scripts/rollout_trial.py $(M)

# make trial-down M=004   (apply migrations/004_*.down.sql under the same load)
trial-down:
	python scripts/rollout_trial.py $(M) --down

# put staging back to the production state before the next trial
reset-staging:
	python scripts/reset_staging.py

sync:
	python scripts/partner_sync.py

# two nights of Larkspan's sync with the IBD-RING close running, see docs/partner-sync.md
# make replay L=baseline   (L is just a label for the row in replay-runs.csv)
replay:
	python scripts/replay_night.py $(L)

# keep the IBD-RING close open for 45 s, to look at it from pgAdmin and the db log
reconcile-hold:
	python scripts/replay_night.py --hold 45

# one read-only pull for Larkspan from the window of the last stale replay
backfill:
	python scripts/replay_night.py --backfill

# merge gate, the same checks CI runs: scripts/gate.py, .github/workflows/gate.yml
# make gate   or   ROWS=200000 make gate   (the size CI restores)
gate:
	python scripts/gate.py

test:
	pytest -q
