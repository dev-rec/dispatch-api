-- 004: index for the keyset partner sync (dispatch/sync.py)
DROP INDEX IF EXISTS ix_shipments_sync;
CREATE INDEX ix_shipments_sync ON shipments (updated_at, id);
