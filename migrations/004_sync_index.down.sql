-- migrate: no-transaction
-- undo 004: flag to offset first
DROP INDEX CONCURRENTLY IF EXISTS ix_shipments_sync;
