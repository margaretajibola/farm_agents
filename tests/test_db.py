"""Task 1 tests: schema, seed, roles, connection helpers and tool stubs."""

import inspect
import json
from datetime import datetime, timezone
from decimal import Decimal

import psycopg
import pytest
from psycopg import errors

TABLES = {
    "products",
    "stock",
    "customers",
    "orders",
    "order_items",
    "delivery_zones",
    "delivery_slots",
}
VIEWS = {"v_products_in_stock", "v_delivery_options"}


def scalar(conn, query, params=None):
    return conn.execute(query, params).fetchone()[0]


def counts(conn):
    return {
        table: scalar(conn, f"SELECT count(*) FROM {table}")  # table names are constants
        for table in sorted(TABLES)
    }


# --------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------


def test_schema_creates_all_tables(admin_conn):
    rows = admin_conn.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
    ).fetchall()
    assert {r[0] for r in rows} == TABLES


def test_schema_creates_both_views(admin_conn):
    rows = admin_conn.execute(
        "SELECT table_name FROM information_schema.views WHERE table_schema = 'public'"
    ).fetchall()
    assert {r[0] for r in rows} == VIEWS


@pytest.mark.parametrize(
    "table, expected",
    [
        ("products", {"id", "name", "category", "unit", "price", "seasonal", "season_months"}),
        ("stock", {"product_id", "quantity", "updated_at"}),
        ("customers", {"id", "name", "email", "postcode"}),
        ("orders", {"id", "customer_id", "status", "delivery_slot_id", "created_at"}),
        ("order_items", {"order_id", "product_id", "quantity", "unit_price"}),
        ("delivery_zones", {"id", "name", "postcode_prefix", "fee", "min_order"}),
        ("delivery_slots", {"id", "zone_id", "day_of_week", "time_window", "capacity"}),
    ],
)
def test_table_columns_match_spec(admin_conn, table, expected):
    rows = admin_conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = %s",
        (table,),
    ).fetchall()
    assert {r[0] for r in rows} == expected


def test_order_status_is_restricted(admin_conn):
    with pytest.raises(errors.CheckViolation):
        admin_conn.execute("INSERT INTO orders (customer_id, status) VALUES (1, 'shipped')")


def test_new_order_defaults_to_draft(admin_conn):
    with admin_conn.transaction(force_rollback=True):
        status = scalar(
            admin_conn, "INSERT INTO orders (customer_id) VALUES (1) RETURNING status"
        )
    assert status == "draft"


def test_stock_cannot_go_negative(admin_conn):
    with pytest.raises(errors.CheckViolation):
        admin_conn.execute("UPDATE stock SET quantity = -1 WHERE product_id = 1")


def test_order_item_quantity_must_be_positive(admin_conn):
    with pytest.raises(errors.CheckViolation):
        with admin_conn.transaction(force_rollback=True):
            order_id = scalar(
                admin_conn, "INSERT INTO orders (customer_id) VALUES (1) RETURNING id"
            )
            admin_conn.execute(
                "INSERT INTO order_items (order_id, product_id, quantity, unit_price) "
                "VALUES (%s, 1, 0, 1.00)",
                (order_id,),
            )


def test_season_months_must_be_real_months(admin_conn):
    with pytest.raises(errors.CheckViolation):
        admin_conn.execute("UPDATE products SET season_months = '{13}' WHERE id = 1")


# --------------------------------------------------------------------------
# Seed
# --------------------------------------------------------------------------


def test_seed_fills_every_table(admin_conn):
    assert all(n > 0 for n in counts(admin_conn).values()), counts(admin_conn)


def test_every_product_has_a_stock_row(admin_conn):
    missing = scalar(
        admin_conn,
        "SELECT count(*) FROM products p LEFT JOIN stock s ON s.product_id = p.id "
        "WHERE s.product_id IS NULL",
    )
    assert missing == 0


def test_seed_covers_the_cases_later_tasks_need(admin_conn):
    # The products used in the SPEC.md flows are in stock.
    for name in ("Tomatoes", "Free-Range Eggs"):
        qty = scalar(
            admin_conn,
            "SELECT s.quantity FROM products p JOIN stock s ON s.product_id = p.id "
            "WHERE p.name = %s",
            (name,),
        )
        assert qty is not None and qty > 0, name

    out_of_stock = scalar(admin_conn, "SELECT count(*) FROM stock WHERE quantity = 0")
    seasonal = scalar(
        admin_conn,
        "SELECT count(*) FROM products WHERE seasonal AND cardinality(season_months) > 0",
    )
    year_round = scalar(admin_conn, "SELECT count(*) FROM products WHERE NOT seasonal")
    m5v = scalar(
        admin_conn, "SELECT count(*) FROM delivery_zones WHERE postcode_prefix = 'M5V'"
    )
    friday_m5v = scalar(
        admin_conn,
        "SELECT count(*) FROM v_delivery_options "
        "WHERE postcode_prefix = 'M5V' AND day_of_week = 'friday' AND remaining > 0",
    )
    full_slots = scalar(
        admin_conn, "SELECT count(*) FROM v_delivery_options WHERE remaining = 0"
    )
    with_min_order = scalar(
        admin_conn, "SELECT count(*) FROM delivery_zones WHERE min_order > 0"
    )
    assert out_of_stock >= 1
    assert seasonal >= 1
    assert year_round >= 1
    assert m5v == 1
    assert friday_m5v >= 1
    assert full_slots >= 1
    assert with_min_order >= 1


def test_seed_customers_are_synthetic(admin_conn):
    real_looking = scalar(
        admin_conn, "SELECT count(*) FROM customers WHERE email NOT LIKE '%@example.com'"
    )
    assert real_looking == 0


def test_in_stock_view_hides_out_of_stock_products(admin_conn):
    in_view = scalar(admin_conn, "SELECT count(*) FROM v_products_in_stock")
    in_stock = scalar(admin_conn, "SELECT count(*) FROM stock WHERE quantity > 0")
    zero_in_view = scalar(
        admin_conn, "SELECT count(*) FROM v_products_in_stock WHERE quantity <= 0"
    )
    assert in_view == in_stock
    assert zero_in_view == 0


def test_delivery_view_counts_only_confirmed_orders(admin_conn):
    slot_id, booked = admin_conn.execute(
        "SELECT slot_id, booked FROM v_delivery_options WHERE remaining > 0 LIMIT 1"
    ).fetchone()
    with admin_conn.transaction(force_rollback=True):
        admin_conn.execute(
            "INSERT INTO orders (customer_id, status, delivery_slot_id) "
            "VALUES (1, 'draft', %s), (1, 'cancelled', %s)",
            (slot_id, slot_id),
        )
        unchanged = scalar(
            admin_conn, "SELECT booked FROM v_delivery_options WHERE slot_id = %s", (slot_id,)
        )
        admin_conn.execute(
            "INSERT INTO orders (customer_id, status, delivery_slot_id) "
            "VALUES (1, 'confirmed', %s)",
            (slot_id,),
        )
        after = scalar(
            admin_conn, "SELECT booked FROM v_delivery_options WHERE slot_id = %s", (slot_id,)
        )
    assert unchanged == booked
    assert after == booked + 1


def test_loading_twice_gives_the_same_data(test_db):
    from db.seed import load_all

    with psycopg.connect(test_db["admin"]) as conn:
        before = counts(conn)
        load_all(conn)
        after = counts(conn)
        # New ids continue after the seeded ones instead of colliding with them.
        new_id = scalar(conn, "INSERT INTO orders (customer_id) VALUES (1) RETURNING id")
        max_seeded = scalar(conn, "SELECT max(id) FROM orders WHERE id <> %s", (new_id,))
        conn.rollback()
    assert before == after
    assert new_id == max_seeded + 1


# --------------------------------------------------------------------------
# Roles
# --------------------------------------------------------------------------


def test_both_roles_exist_and_can_log_in(admin_conn):
    rows = admin_conn.execute(
        "SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole "
        "FROM pg_roles WHERE rolname IN ('farm_readonly', 'farm_orders')"
    ).fetchall()
    assert {r[0] for r in rows} == {"farm_readonly", "farm_orders"}
    for name, can_login, is_super, create_db, create_role in rows:
        assert can_login, name
        assert not (is_super or create_db or create_role), name


def test_readonly_can_read_tables_and_views(as_readonly):
    assert scalar(as_readonly, "SELECT current_user") == "farm_readonly"
    for relation in sorted(TABLES | VIEWS):
        assert scalar(as_readonly, f"SELECT count(*) FROM {relation}") >= 0


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO products (name, category, unit, price) VALUES ('X', 'pantry', 'jar', 1)",
        "UPDATE products SET price = 0",
        "UPDATE stock SET quantity = 0",
        "DELETE FROM stock",
        "INSERT INTO customers (name, email, postcode) VALUES ('X', 'x@example.com', 'M5V')",
        "INSERT INTO orders (customer_id) VALUES (1)",
        "UPDATE orders SET status = 'confirmed'",
        "DELETE FROM orders",
        "INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (1, 2, 1, 1)",
        "DELETE FROM order_items",
        "UPDATE delivery_zones SET fee = 0",
        "UPDATE delivery_slots SET capacity = 100",
        "TRUNCATE orders CASCADE",
        "CREATE TABLE sneaky (id int)",
        "DROP TABLE products CASCADE",
    ],
)
def test_readonly_cannot_write(as_readonly, statement):
    with pytest.raises(errors.InsufficientPrivilege):
        as_readonly.execute(statement)


def test_orders_role_can_place_an_order_in_one_transaction(as_orders):
    assert scalar(as_orders, "SELECT current_user") == "farm_orders"
    product_id, price, before = as_orders.execute(
        "SELECT p.id, p.price, s.quantity FROM products p "
        "JOIN stock s ON s.product_id = p.id WHERE s.quantity >= 2 LIMIT 1"
    ).fetchone()

    order_id = scalar(
        as_orders, "INSERT INTO orders (customer_id) VALUES (1) RETURNING id"
    )
    as_orders.execute(
        "INSERT INTO order_items (order_id, product_id, quantity, unit_price) "
        "VALUES (%s, %s, 2, %s)",
        (order_id, product_id, price),
    )
    as_orders.execute(
        "UPDATE order_items SET quantity = 1 WHERE order_id = %s AND product_id = %s",
        (order_id, product_id),
    )
    as_orders.execute(
        "UPDATE stock SET quantity = quantity - 1, updated_at = now() WHERE product_id = %s",
        (product_id,),
    )
    as_orders.execute("UPDATE orders SET status = 'confirmed' WHERE id = %s", (order_id,))

    after = scalar(
        as_orders, "SELECT quantity FROM stock WHERE product_id = %s", (product_id,)
    )
    status = scalar(as_orders, "SELECT status FROM orders WHERE id = %s", (order_id,))
    assert after == before - 1
    assert status == "confirmed"
    # the as_orders fixture rolls all of this back


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE products SET price = 0",
        "INSERT INTO products (name, category, unit, price) VALUES ('X', 'pantry', 'jar', 1)",
        "INSERT INTO stock (product_id, quantity) VALUES (1, 5)",
        "UPDATE stock SET product_id = 2 WHERE product_id = 1",
        "DELETE FROM stock",
        "INSERT INTO customers (name, email, postcode) VALUES ('X', 'x@example.com', 'M5V')",
        "UPDATE customers SET email = 'x@example.com'",
        "DELETE FROM orders",
        "DELETE FROM order_items",
        "UPDATE delivery_zones SET fee = 0",
        "UPDATE delivery_slots SET capacity = 100",
        "TRUNCATE orders CASCADE",
        "CREATE TABLE sneaky (id int)",
        "DROP TABLE orders CASCADE",
    ],
)
def test_orders_role_cannot_do_anything_else(as_orders, statement):
    with pytest.raises(errors.InsufficientPrivilege):
        as_orders.execute(statement)


# --------------------------------------------------------------------------
# farm/db.py
# --------------------------------------------------------------------------


def test_read_conn_connects_as_readonly_and_returns_dict_rows(test_db):
    from farm.db import read_conn

    with read_conn() as conn:
        row = conn.execute("SELECT current_user AS who").fetchone()
        product = conn.execute("SELECT name, price FROM products ORDER BY id LIMIT 1").fetchone()
    assert row == {"who": "farm_readonly"}
    assert set(product) == {"name", "price"}
    assert conn.closed


def test_read_conn_rejects_writes(test_db):
    from farm.db import read_conn

    with pytest.raises(psycopg.Error):
        with read_conn() as conn:
            conn.execute("UPDATE stock SET quantity = 0")


def test_orders_conn_connects_as_orders_role(test_db):
    from farm.db import orders_conn

    with orders_conn() as conn:
        row = conn.execute("SELECT current_user AS who").fetchone()
    assert row == {"who": "farm_orders"}
    assert conn.closed


def test_orders_conn_commits_on_success(test_db, admin_conn):
    from farm.db import orders_conn, read_conn

    with orders_conn() as conn:
        order_id = conn.execute(
            "INSERT INTO orders (customer_id) VALUES (1) RETURNING id"
        ).fetchone()["id"]
    try:
        with read_conn() as conn:
            row = conn.execute("SELECT status FROM orders WHERE id = %s", (order_id,)).fetchone()
        assert row == {"status": "draft"}
    finally:
        admin_conn.execute("DELETE FROM orders WHERE id = %s", (order_id,))


def test_orders_conn_rolls_back_on_error(test_db):
    from farm.db import orders_conn, read_conn

    order_id = None
    with pytest.raises(RuntimeError, match="boom"):
        with orders_conn() as conn:
            order_id = conn.execute(
                "INSERT INTO orders (customer_id) VALUES (1) RETURNING id"
            ).fetchone()["id"]
            raise RuntimeError("boom")
    with read_conn() as conn:
        row = conn.execute("SELECT 1 FROM orders WHERE id = %s", (order_id,)).fetchone()
    assert order_id is not None
    assert row is None


@pytest.mark.parametrize(
    "helper, variable",
    [("read_conn", "DATABASE_URL_READONLY"), ("orders_conn", "DATABASE_URL_ORDERS")],
)
def test_missing_url_gives_a_clear_error(monkeypatch, helper, variable):
    import farm.db

    monkeypatch.delenv(variable, raising=False)
    with pytest.raises(RuntimeError, match=variable):
        with getattr(farm.db, helper)():
            pass


# --------------------------------------------------------------------------
# farm/models.py
# --------------------------------------------------------------------------


def test_error_helper_matches_the_tool_contract():
    from farm.models import error, is_error

    assert error("Unknown product") == {"error": "Unknown product"}
    assert is_error(error("x"))
    assert not is_error({"product": "Tomatoes"})


def test_to_jsonable_makes_database_rows_serializable():
    from farm.models import to_jsonable

    row = {
        "price": Decimal("4.50"),
        "updated_at": datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc),
        "season_months": [6, 7, 8],
        "items": [{"unit_price": Decimal("6.50")}],
    }
    result = to_jsonable(row)
    assert result == {
        "price": 4.5,
        "updated_at": "2026-12-01T09:30:00+00:00",
        "season_months": [6, 7, 8],
        "items": [{"unit_price": 6.5}],
    }
    json.dumps(result)


def test_order_item_input_validates_quantity():
    from pydantic import ValidationError

    from farm.models import OrderItemInput

    assert OrderItemInput(product="Tomatoes", quantity=3).quantity == 3
    with pytest.raises(ValidationError):
        OrderItemInput(product="Tomatoes", quantity=0)


# --------------------------------------------------------------------------
# Tool stubs: names and parameters are the contract from SPEC.md
# --------------------------------------------------------------------------

TOOL_CONTRACT = [
    ("farm.tools.inventory", "check_stock", ["product"], ("Tomatoes",)),
    ("farm.tools.inventory", "list_in_season", ["month"], (7,)),
    ("farm.tools.inventory", "search_products", ["query", "category"], ("egg", "eggs")),
    ("farm.tools.orders", "get_price", ["product", "quantity"], ("Tomatoes", 3)),
    (
        "farm.tools.orders",
        "create_draft_order",
        ["customer_id", "items"],
        (1, [{"product": "Tomatoes", "quantity": 3}]),
    ),
    ("farm.tools.orders", "confirm_order", ["order_id"], (1,)),
    ("farm.tools.orders", "cancel_order", ["order_id"], (1,)),
    ("farm.tools.orders", "get_order", ["order_id"], (1,)),
    ("farm.tools.delivery", "get_delivery_options", ["postcode"], ("M5V 2T6",)),
    ("farm.tools.delivery", "check_slot", ["zone_id", "day"], (1, "friday")),
    ("farm.tools.delivery", "delivery_fee", ["postcode", "order_total"], ("M5V 2T6", 25.0)),
]
TOOL_IDS = [f"{module.rsplit('.', 1)[1]}.{name}" for module, name, _, _ in TOOL_CONTRACT]


def _tool(module, name):
    import importlib

    return getattr(importlib.import_module(module), name)


@pytest.mark.parametrize("module, name, params, args", TOOL_CONTRACT, ids=TOOL_IDS)
def test_tool_signature_matches_spec(module, name, params, args):
    tool = _tool(module, name)
    signature = inspect.signature(tool)
    assert list(signature.parameters) == params
    assert inspect.getdoc(tool), f"{name} needs a docstring"
    for parameter in signature.parameters.values():
        assert parameter.annotation is not inspect.Parameter.empty, parameter.name
    assert signature.return_annotation is dict


@pytest.mark.parametrize("module, name, params, args", TOOL_CONTRACT, ids=TOOL_IDS)
def test_tool_stub_raises_not_implemented(module, name, params, args):
    with pytest.raises(NotImplementedError):
        _tool(module, name)(*args)
