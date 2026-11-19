# Sync index rollout (CR-2026-0412)
- Pre-check: no idle-in-transaction sessions.
- Up: 004, drop invalid + build CONCURRENTLY: 34 ms, p95 2.9.
- Then: indisvalid true, SYNC_CURSOR=keyset. Sync 0/0.
- Rollback: flag to offset, then 004 down: 4 ms.
- Rejected: plain build (930 ms), IF NOT EXISTS (p95 235).
- Next: cursor inside Larkspan's next link.
