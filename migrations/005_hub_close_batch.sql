-- 005: batch id for each hub close, so finance can match a closing to its ledger post (FIN-131)
ALTER TABLE shipments ADD COLUMN close_batch uuid;
ALTER TABLE shipments ALTER COLUMN close_batch SET DEFAULT gen_random_uuid();