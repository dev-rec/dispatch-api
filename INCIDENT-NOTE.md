# LRK-2291: IBD-RING parcels stale at Larkspan
- Cause: the hub close commits after it's updated_at, behind the cursor
- Rejected: clock_timestamp() (1,100), 1h overlap (11.2% re-sent)
- Fix: first keyset page re-reads 120s (2x the close deadline), 3/3 pass, 1.1%
- Larkspan: One pull from an earlier since nothing rewrittern