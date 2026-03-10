-- 003: raw scanner events (one row per scan from the courier app)
CREATE TABLE courier_scans (
    id          bigserial PRIMARY KEY,
    shipment_id bigint NOT NULL,
    courier_id  int NOT NULL,
    hub         text NOT NULL,
    status      text NOT NULL,
    scanned_at  timestamptz NOT NULL DEFAULT now()
);
