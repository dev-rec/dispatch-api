-- 001: partners and shipments
CREATE TABLE partners (
    id    int PRIMARY KEY,
    code  text NOT NULL UNIQUE,
    name  text NOT NULL
);

CREATE TABLE shipments (
    id          bigserial PRIMARY KEY,
    tracking_no text NOT NULL,
    partner_id  int NOT NULL,
    origin_hub  text NOT NULL,
    dest_hub    text NOT NULL,
    status      text NOT NULL,
    weight_g    int NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);
