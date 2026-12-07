"""Database connections for the tools.

Two helpers, one per database role (docs/SPEC.md, "Safety"):

- `read_conn()` connects as `farm_readonly`. Every tool that only reads uses it.
- `orders_conn()` connects as `farm_orders`. Only the orders tools use it.

Both are context managers and both return rows as dicts:

    with read_conn() as conn:
        row = conn.execute(
            "SELECT name, price FROM products WHERE name = %s", (name,)
        ).fetchone()

The block is one transaction. It commits when the block ends normally and
rolls back if the block raises. The connection is closed either way.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

load_dotenv()

READONLY_URL_VAR = "DATABASE_URL_READONLY"
ORDERS_URL_VAR = "DATABASE_URL_ORDERS"


def _url(variable: str) -> str:
    url = os.environ.get(variable)
    if not url:
        raise RuntimeError(
            f"{variable} is not set. Copy .env.example to .env and fill it in."
        )
    return url


@contextmanager
def read_conn() -> Iterator[psycopg.Connection]:
    """Open a read-only connection as the `farm_readonly` role."""
    with psycopg.connect(_url(READONLY_URL_VAR), row_factory=dict_row) as conn:
        # Second lock on top of the role's grants.
        conn.read_only = True
        yield conn


@contextmanager
def orders_conn() -> Iterator[psycopg.Connection]:
    """Open a connection as the `farm_orders` role. Orders tools only."""
    with psycopg.connect(_url(ORDERS_URL_VAR), row_factory=dict_row) as conn:
        yield conn
