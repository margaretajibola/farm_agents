"""Shared pytest fixtures.

Database tests need TEST_DATABASE_URL: an admin connection string for a
Postgres server where the tests may create and drop a scratch database.
Each test session builds its own `farm_test_<random>` database, loads the
schema, roles and seed into it, and drops it at the end. Nothing else on the
server is touched, except that the two farm roles are created if missing
(roles are server-wide in Postgres).

On a server that checks passwords, also set FARM_READONLY_PASSWORD and
FARM_ORDERS_PASSWORD so the tests can log in as the two roles.
"""

import os
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Read TEST_DATABASE_URL (and the role passwords) from the project's .env.
# Variables already set in the shell win.
load_dotenv(ROOT / ".env")


def _conninfo(base: str, **overrides) -> str:
    """Return `base` with some fields replaced. A None value removes the field."""
    params = {**conninfo_to_dict(base), **overrides}
    return make_conninfo(**{k: v for k, v in params.items() if v is not None})


@pytest.fixture(scope="session")
def test_db():
    """Create a scratch database, load everything, and yield its URLs.

    Yields a dict with keys `admin`, `readonly` and `orders`. The matching
    DATABASE_URL_* variables are set for the whole session, so `farm.db`
    and the tools connect to the scratch database.
    """
    server_url = os.environ.get("TEST_DATABASE_URL")
    if not server_url:
        pytest.skip("TEST_DATABASE_URL is not set (see .env.example)")

    from db.seed import load_all

    readonly_password = os.environ.get("FARM_READONLY_PASSWORD")
    orders_password = os.environ.get("FARM_ORDERS_PASSWORD")
    name = f"farm_test_{uuid.uuid4().hex[:12]}"

    with psycopg.connect(server_url, autocommit=True) as server:
        # UTF8 on purpose: a server created with the C locale defaults to
        # SQL_ASCII, and psycopg then returns text columns as bytes.
        server.execute(
            sql.SQL("CREATE DATABASE {} ENCODING 'UTF8' TEMPLATE template0").format(
                sql.Identifier(name)
            )
        )

    urls = {
        "admin": _conninfo(server_url, dbname=name),
        "readonly": _conninfo(
            server_url, dbname=name, user="farm_readonly", password=readonly_password
        ),
        "orders": _conninfo(
            server_url, dbname=name, user="farm_orders", password=orders_password
        ),
    }

    patch = pytest.MonkeyPatch()
    try:
        with psycopg.connect(urls["admin"]) as conn:
            load_all(
                conn,
                readonly_password=readonly_password,
                orders_password=orders_password,
            )
        patch.setenv("DATABASE_URL_ADMIN", urls["admin"])
        patch.setenv("DATABASE_URL_READONLY", urls["readonly"])
        patch.setenv("DATABASE_URL_ORDERS", urls["orders"])
        yield urls
    finally:
        patch.undo()
        with psycopg.connect(server_url, autocommit=True) as server:
            server.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(name)
                )
            )


@pytest.fixture
def admin_conn(test_db):
    """Autocommit connection to the scratch database as its owner."""
    with psycopg.connect(test_db["admin"], autocommit=True) as conn:
        yield conn


@pytest.fixture
def as_readonly(test_db):
    """Plain connection as farm_readonly. Always rolled back."""
    conn = psycopg.connect(test_db["readonly"])
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


@pytest.fixture
def as_orders(test_db):
    """Plain connection as farm_orders. Always rolled back."""
    conn = psycopg.connect(test_db["orders"])
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()
