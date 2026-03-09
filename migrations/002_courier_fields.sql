-- 002: courier assignment and scan counters on shipments
ALTER TABLE shipments
    ADD COLUMN courier_id   int,
    ADD COLUMN scan_count   int NOT NULL DEFAULT 0,
    ADD COLUMN last_scan_at timestamptz;
