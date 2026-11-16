# Corran Freight dispatch API
M ?= none
SQL ?=
# optional: override the staging row count, e.g. make restore SQL=... ROWS=3000000
ROWS ?=
PSQL ?= docker compose exec -T db psql -U dispatch -d dispatch

.PHONY: up down restore migrate api trial trial-down reset-staging sync test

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

test:
	pytest -q
