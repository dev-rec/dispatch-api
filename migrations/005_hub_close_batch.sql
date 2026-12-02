-- 005: batch id for each hub close, so finance can match a closing to its ledger post (FIN-131)
ALTER TABLE shipments ADD COLUMN close_batch uuid DEFAULT gen_random_uuid();
CREATE INDEX ix_shipments_hub_close ON shipments (dest_hub, status, last_scan_at);
