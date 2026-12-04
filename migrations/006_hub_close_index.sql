-- migrate: no-transaction
CREATE INDEX CONCURRENTLY ix_shipments_hub_close ON shipments (dest_hub, status, last_scan_at);
