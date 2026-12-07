"""Load the schema, roles and synthetic seed data.

Usage (from the project root, with DATABASE_URL_ADMIN set in .env):

    python -m db.seed

This RESETS the data: every table is emptied and refilled with the same
synthetic rows, so any orders placed since the last load are lost. All data
here is made up. Never put real customer data in this file.
"""

import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql

DB_DIR = Path(__file__).resolve().parent

# name, category, unit, price, season_months (empty = all year), stock
PRODUCTS = [
    ("Tomatoes", "vegetables", "kg", "4.50", [6, 7, 8, 9, 10], 40),
    ("Carrots", "vegetables", "kg", "2.80", [], 60),
    ("Potatoes", "vegetables", "kg", "2.20", [], 120),
    ("Onions", "vegetables", "kg", "2.00", [], 80),
    ("Kale", "vegetables", "bunch", "3.00", [], 25),
    ("Spinach", "vegetables", "bag", "3.50", [], 18),
    ("Cucumbers", "vegetables", "each", "1.50", [6, 7, 8, 9], 30),
    ("Sweet Corn", "vegetables", "each", "1.25", [7, 8, 9], 0),
    ("Asparagus", "vegetables", "bunch", "5.50", [4, 5, 6], 0),
    ("Pumpkin", "vegetables", "each", "6.00", [9, 10, 11], 12),
    ("Apples", "fruit", "kg", "3.80", [8, 9, 10, 11], 75),
    ("Pears", "fruit", "kg", "4.20", [8, 9, 10], 20),
    ("Strawberries", "fruit", "punnet", "5.00", [6, 7], 0),
    ("Blueberries", "fruit", "punnet", "6.00", [7, 8], 3),
    ("Whole Milk", "dairy", "litre", "2.60", [], 50),
    ("Cheddar Cheese", "dairy", "200 g block", "7.50", [], 22),
    ("Butter", "dairy", "250 g block", "5.25", [], 30),
    ("Plain Yogurt", "dairy", "500 g tub", "4.00", [], 16),
    ("Free-Range Eggs", "eggs", "dozen", "6.50", [], 36),
    ("Duck Eggs", "eggs", "half dozen", "5.50", [], 0),
    ("Sourdough Loaf", "bakery", "each", "6.00", [], 14),
    ("Oat Cookies", "bakery", "pack", "4.50", [], 20),
    ("Wildflower Honey", "pantry", "jar", "9.00", [], 28),
    ("Strawberry Jam", "pantry", "jar", "6.50", [], 24),
    ("Apple Cider", "pantry", "litre", "5.00", [9, 10, 11, 12], 32),
]

# name, email, postcode. The last customer lives outside every delivery zone.
CUSTOMERS = [
    ("Avery Stone", "avery.stone@example.com", "M5V 2T6"),
    ("Jordan Fields", "jordan.fields@example.com", "M4K 1N2"),
    ("Riley Brook", "riley.brook@example.com", "M6G 3A9"),
    ("Morgan Hale", "morgan.hale@example.com", "L4C 5E1"),
    ("Casey Wren", "casey.wren@example.com", "K1A 0B1"),
]

# name, postcode_prefix, fee, min_order
ZONES = [
    ("Downtown West", "M5V", "5.00", "20.00"),
    ("Riverdale", "M4K", "6.00", "20.00"),
    ("Christie Pits", "M6G", "6.00", "0.00"),
    ("Richmond Hill", "L4C", "12.00", "50.00"),
]

# postcode_prefix, day_of_week, time_window, capacity
SLOTS = [
    ("M5V", "tuesday", "09:00-12:00", 2),  # full: see ORDERS below
    ("M5V", "friday", "09:00-12:00", 8),
    ("M5V", "friday", "14:00-17:00", 8),
    ("M5V", "saturday", "10:00-13:00", 10),
    ("M4K", "wednesday", "09:00-12:00", 6),
    ("M4K", "friday", "14:00-17:00", 6),
    ("M4K", "saturday", "10:00-13:00", 6),
    ("M6G", "thursday", "14:00-17:00", 5),
    ("M6G", "saturday", "10:00-13:00", 5),
    ("L4C", "saturday", "13:00-16:00", 4),
]

# customer email, status, slot (postcode_prefix, day, window) or None, items
# The two confirmed Tuesday orders fill the M5V Tuesday slot.
ORDERS = [
    (
        "avery.stone@example.com",
        "confirmed",
        ("M5V", "tuesday", "09:00-12:00"),
        [("Potatoes", 5), ("Free-Range Eggs", 2), ("Whole Milk", 2)],
    ),
    (
        "avery.stone@example.com",
        "confirmed",
        ("M5V", "tuesday", "09:00-12:00"),
        [("Sourdough Loaf", 2), ("Wildflower Honey", 1), ("Butter", 1)],
    ),
    (
        "jordan.fields@example.com",
        "confirmed",
        ("M4K", "friday", "14:00-17:00"),
        [("Apples", 3), ("Cheddar Cheese", 1), ("Carrots", 2)],
    ),
    (
        "riley.brook@example.com",
        "cancelled",
        ("M6G", "saturday", "10:00-13:00"),
        [("Pumpkin", 1)],
    ),
]

TABLES = [
    "order_items",
    "orders",
    "delivery_slots",
    "delivery_zones",
    "stock",
    "customers",
    "products",
]


def apply_schema(conn: psycopg.Connection) -> None:
    """Create the tables and views. Safe to run again."""
    conn.execute((DB_DIR / "schema.sql").read_text())


def apply_roles(
    conn: psycopg.Connection,
    readonly_password: str | None = None,
    orders_password: str | None = None,
) -> None:
    """Create the two roles and their grants.

    A password is only changed when one is passed in, so running this again
    without passwords leaves the existing ones alone.
    """
    conn.execute((DB_DIR / "roles.sql").read_text())
    for role, password in (
        ("farm_readonly", readonly_password),
        ("farm_orders", orders_password),
    ):
        if password:
            conn.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(password)
                )
            )


def seed(conn: psycopg.Connection) -> None:
    """Empty every table and insert the synthetic data."""
    conn.execute(
        sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(
            sql.SQL(", ").join(sql.Identifier(t) for t in TABLES)
        )
    )
    with conn.cursor() as cur:
        product_ids = {}
        for name, category, unit, price, months, quantity in PRODUCTS:
            cur.execute(
                "INSERT INTO products (name, category, unit, price, seasonal, season_months) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (name, category, unit, price, bool(months), months),
            )
            product_ids[name] = (cur.fetchone()[0], price)
            cur.execute(
                "INSERT INTO stock (product_id, quantity) VALUES (%s, %s)",
                (product_ids[name][0], quantity),
            )

        customer_ids = {}
        for name, email, postcode in CUSTOMERS:
            cur.execute(
                "INSERT INTO customers (name, email, postcode) VALUES (%s, %s, %s) RETURNING id",
                (name, email, postcode),
            )
            customer_ids[email] = cur.fetchone()[0]

        zone_ids = {}
        for name, prefix, fee, min_order in ZONES:
            cur.execute(
                "INSERT INTO delivery_zones (name, postcode_prefix, fee, min_order) "
                "VALUES (%s, %s, %s, %s) RETURNING id",
                (name, prefix, fee, min_order),
            )
            zone_ids[prefix] = cur.fetchone()[0]

        slot_ids = {}
        for prefix, day, window, capacity in SLOTS:
            cur.execute(
                "INSERT INTO delivery_slots (zone_id, day_of_week, time_window, capacity) "
                "VALUES (%s, %s, %s, %s) RETURNING id",
                (zone_ids[prefix], day, window, capacity),
            )
            slot_ids[(prefix, day, window)] = cur.fetchone()[0]

        for email, status, slot, items in ORDERS:
            cur.execute(
                "INSERT INTO orders (customer_id, status, delivery_slot_id) "
                "VALUES (%s, %s, %s) RETURNING id",
                (customer_ids[email], status, slot_ids[slot] if slot else None),
            )
            order_id = cur.fetchone()[0]
            for product, quantity in items:
                product_id, price = product_ids[product]
                cur.execute(
                    "INSERT INTO order_items (order_id, product_id, quantity, unit_price) "
                    "VALUES (%s, %s, %s, %s)",
                    (order_id, product_id, quantity, price),
                )


def load_all(
    conn: psycopg.Connection,
    readonly_password: str | None = None,
    orders_password: str | None = None,
) -> None:
    """Apply schema, roles and seed in one transaction, then commit."""
    apply_schema(conn)
    apply_roles(conn, readonly_password, orders_password)
    seed(conn)
    conn.commit()


def main() -> int:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass

    url = os.environ.get("DATABASE_URL_ADMIN")
    if not url:
        print("DATABASE_URL_ADMIN is not set. Copy .env.example to .env and fill it in.")
        return 1

    with psycopg.connect(url) as conn:
        load_all(
            conn,
            readonly_password=os.environ.get("FARM_READONLY_PASSWORD"),
            orders_password=os.environ.get("FARM_ORDERS_PASSWORD"),
        )
        with conn.cursor() as cur:
            for table in reversed(TABLES):
                cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
                print(f"{table:16} {cur.fetchone()[0]:4} rows")
    print("Schema, roles and seed data loaded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
