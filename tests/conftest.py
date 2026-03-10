import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# point the app at the test db before anything imports config
os.environ.setdefault(
    "TEST_DATABASE_URL", "postgresql://dispatch:dispatch_local@localhost:5434/dispatch_test"
)
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated():
    subprocess.run([sys.executable, "-m", "dispatch.migrate", "--test"], cwd=ROOT, check=True,
                   stdout=subprocess.DEVNULL)


@pytest.fixture
def db():
    conn = psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True, row_factory=dict_row)
    conn.execute("TRUNCATE courier_scans, shipments, partners RESTART IDENTITY")
    conn.execute("INSERT INTO partners VALUES (1, 'LRK', 'Larkspan Warehousing')")
    # 1,250 shipments: three bulk-import batches of 300 share one timestamp each
    conn.execute(
        "INSERT INTO shipments (tracking_no, partner_id, origin_hub, dest_hub, status, weight_g, updated_at) "
        "SELECT 'CF' || lpad(i::text, 9, '0'), 1, 'LOS-APAPA', 'ABV-IDU', 'at_hub', 1000, "
        "CASE WHEN i <= 900 THEN timestamptz '2026-11-25 20:00:00.123456+01' + ((i - 1) / 300) * interval '1 hour' "
        "ELSE timestamptz '2026-11-25 18:00:00+01' + i * interval '17 seconds 1 microsecond' END "
        "FROM generate_series(1, 1250) i"
    )
    yield conn
    conn.close()
