# Corran Freight dispatch API
SQL ?=
# optional: override the staging row count, e.g. make restore SQL=... ROWS=3000000
ROWS ?=
PSQL ?= docker compose exec -T db psql -U dispatch -d dispatch

.PHONY: up down restore migrate api test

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

test:
	pytest -q
