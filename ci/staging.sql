-- Corran Freight - staging rebuild: dispatch database, shipments
-- Built from production table statistics (pg_class / pg_stats, taken 26 Nov 2026).
--
-- Why a rebuild script and not a dump: a dump of 2.3 M shipments takes minutes to
-- restore and carries customer addresses. This script recreates the same shape
-- deterministically (fixed seed, no parallel workers) in about 15 seconds.
--
--   production shipments     2,314,907 rows (staging default below: 2,000,000)
--   partners                 7 (Larkspan Warehousing pulls the nightly sync)
--   status mix (pg_stats)    delivered 81%, in_transit 7%, at_hub 6%,
--                            out_for_delivery 4%, picked_up 2%
--   updated_at               2025-05-01 to 2026-11-25, microsecond precision
--   schema                   migrations 001-004 applied (as production since 19 Nov)
--   indexes                  shipments_pkey, ix_shipments_sync (updated_at, id), valid
--
-- Last night's traffic is not in here: scripts/replay_night.py stages it on the
-- current clock at the start of every replay, so each run starts the same way.
--
-- Load:     make restore SQL="<this file>"
-- Row count: change the default below, or pass -v shipment_rows=3000000 to psql
--            (make restore SQL=... ROWS=3000000). Keep it at 2,000,000 or more.

\if :{?shipment_rows}
\else
\set shipment_rows 2000000
\endif

SET client_min_messages = warning;
SET max_parallel_workers_per_gather = 0;
SET synchronous_commit = off;

\echo staging rebuild: tables (schema as of migration 004)
DROP TABLE IF EXISTS courier_scans, shipments, partners, schema_migrations CASCADE;

CREATE TABLE schema_migrations (
    version    text PRIMARY KEY,
    applied_at timestamptz DEFAULT now()
);
INSERT INTO schema_migrations (version, applied_at) VALUES
    ('001_init',            '2026-03-03 10:14:00+01'),
    ('002_courier_fields',  '2026-03-09 16:05:00+01'),
    ('003_courier_scans',   '2026-03-10 15:52:00+01'),
    ('004_sync_index',      '2026-11-19 05:12:00+01');

CREATE TABLE partners (
    id    int PRIMARY KEY,
    code  text NOT NULL UNIQUE,
    name  text NOT NULL
);
INSERT INTO partners VALUES
    (1, 'LRK', 'Larkspan Warehousing'),
    (2, 'HBL', 'Harbourline Retail'),
    (3, 'BGP', 'Bluegate Pharma'),
    (4, 'MRD', 'Meridian Electronics'),
    (5, 'NFF', 'Northfield Foods'),
    (6, 'CLB', 'Copperleaf Books'),
    (7, 'TWH', 'Tidewater Home');

CREATE TABLE shipments (
    id           bigserial PRIMARY KEY,
    tracking_no  text NOT NULL,
    partner_id   int NOT NULL,
    origin_hub   text NOT NULL,
    dest_hub     text NOT NULL,
    status       text NOT NULL,
    weight_g     int NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    courier_id   int,
    scan_count   int NOT NULL DEFAULT 0,
    last_scan_at timestamptz
);

CREATE TABLE courier_scans (
    id          bigserial PRIMARY KEY,
    shipment_id bigint NOT NULL,
    courier_id  int NOT NULL,
    hub         text NOT NULL,
    status      text NOT NULL,
    scanned_at  timestamptz NOT NULL DEFAULT now()
);

\echo staging rebuild: generating :shipment_rows shipments (fixed seed)
SELECT setseed(0.1112) \g /dev/null
INSERT INTO shipments (id, tracking_no, partner_id, origin_hub, dest_hub, status, weight_g,
                       created_at, updated_at, courier_id, scan_count, last_scan_at)
SELECT g.i,
       'CF' || lpad(g.i::text, 9, '0'),
       CASE WHEN g.p < 0.34 THEN 1 ELSE 2 + floor(random() * 6)::int END,
       (ARRAY['LOS-APAPA','LOS-IKEJA','IBD-RING','ABV-IDU','PHC-TRANS'])[1 + floor(random() * 5)::int],
       (ARRAY['LOS-APAPA','LOS-IKEJA','IBD-RING','ABV-IDU','PHC-TRANS','KAN-BOMPAI','ENU-EMENE'])[1 + floor(random() * 7)::int],
       CASE WHEN g.s < 0.81 THEN 'delivered' WHEN g.s < 0.88 THEN 'in_transit'
            WHEN g.s < 0.94 THEN 'at_hub' WHEN g.s < 0.98 THEN 'out_for_delivery' ELSE 'picked_up' END,
       200 + floor(random() * 24800)::int,
       g.u - random() * interval '9 days',
       g.u,
       100 + floor(random() * 900)::int,
       1 + floor(random() * 7)::int,
       g.u
FROM (SELECT i, random() AS p, random() AS s,
             timestamptz '2025-05-01 00:00:00+01'
               + (i::float8 / :shipment_rows) * interval '573 days'
               + random() * interval '50 minutes' AS u
      FROM generate_series(1, :shipment_rows) AS i) AS g;
SELECT setval('shipments_id_seq', :shipment_rows) \g /dev/null

\echo staging rebuild: vacuum + analyze
VACUUM (ANALYZE) shipments;
ANALYZE partners, courier_scans, schema_migrations;

\echo staging rebuild: ix_shipments_sync (as 004 built it in production)
CREATE INDEX ix_shipments_sync ON shipments (updated_at, id);
\echo staging rebuild: done
