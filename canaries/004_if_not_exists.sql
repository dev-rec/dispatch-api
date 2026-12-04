-- migrate: no-transaction
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_shipments_sync ON shipments (updated_at, id);