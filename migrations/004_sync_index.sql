-- migrate: no-transaction
-- 004: index for the keyset partner sync (dispatch/sync.py)
DROP INDEX CONCURRENTLY IF EXISTS ix_shipments_sync;
CREATE INDEX CONCURRENTLY ix_shipments_sync ON shipments (updated_at, id);
