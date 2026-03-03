from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from dispatch import config

_pools = {}


def get_pool(url=None):
    url = url or config.DATABASE_URL
    pool = _pools.get(url)
    if pool is None:
        pool = ConnectionPool(
            url,
            min_size=2,
            max_size=config.POOL_MAX,
            kwargs={"autocommit": True, "row_factory": dict_row},
            open=True,
        )
        _pools[url] = pool
    return pool


@contextmanager
def connection(url=None):
    with get_pool(url).connection() as conn:
        yield conn
