import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env(path=ROOT / ".env"):
    # tiny .env reader; real environment variables win
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_env()

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://dispatch:dispatch_local@localhost:5434/dispatch"
)
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://dispatch:dispatch_local@localhost:5434/dispatch_test"
)

PAGE_SIZE = int(os.environ.get("PAGE_SIZE", "500"))

# offset | keyset (see dispatch/sync.py)
SYNC_CURSOR = os.environ.get("SYNC_CURSOR", "offset")
SYNC_OVERLAP_SECONDS= int(os.environ.get("SYNC_OVERLAP_SECONDS", "0"))

POOL_MAX = int(os.environ.get("POOL_MAX", "10"))
