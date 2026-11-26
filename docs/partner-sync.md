# Partner sync (Larkspan Warehousing)

`GET /v1/shipments/changes?since=...` with `SYNC_CURSOR=keyset` (on since 19 Nov).
Larkspan's nightly job, from their integration guide (also in `dispatch/larkspan.py`):

- It follows our `next` link until there is none. Their client can't change before Q2 2027.
- It upserts every row by shipment id, so receiving a row twice is harmless.
- It stores the newest `updated_at` it received and sends that as the next night's `since`.
- Their import raises a duplicate alert when more than 5% of a night's rows are rows they
  already hold unchanged, and the night is re-checked by hand.

Two older partners still use `page=`. That path keeps working until 31 Mar 2027.

## Writers that touch `updated_at`

| Writer | Where | Transaction |
|---|---|---|
| courier scan webhook | `dispatch/scans.py` | one insert + one row, a few ms (200 ms budget) |
| hub close (line-haul) | `dispatch/reconcile.py` | one per hub, all-or-nothing with the ledger export |

## Replay

`make replay L=<label>` plays two nights against the real endpoint with the IBD-RING close
running, and appends one row to `replay-runs.csv`. `make reconcile-hold` keeps the close open
for 45 s. `make backfill` rehearses a one-off pull for Larkspan. See `scripts/replay_night.py`.
