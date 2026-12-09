"""Orders tools: quotes, draft orders, confirmation and cancellation.

Signatures are the contract from docs/SPEC.md. These are the only tools that
may use `farm.db.orders_conn()`; the two that only read (`get_price`,
`get_order`) use `farm.db.read_conn()`.

Rules these tools enforce in code:

- Prices and stock always come from the database.
- A draft does not reserve stock. Stock is checked when the draft is made and
  checked again, under a row lock, inside the confirm transaction.
- Confirming changes stock and status in one transaction, or changes nothing.
- A delivery slot is only saved on a draft, only if it has a place left and
  the order meets the zone's minimum. The place is checked again at confirm.
- A tool never raises to the model. Every failure is `{"error": "..."}`.

`confirm_order` here does not ask the customer anything. The pause for the
customer's explicit yes lives in `farm/agents/orders.py`, which is the only
way the model can reach it.
"""

import difflib
import functools
import logging
import math
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import psycopg
from pydantic import ValidationError

from farm.db import orders_conn, read_conn
from farm.models import OrderItemInput, error, to_jsonable

logger = logging.getLogger(__name__)

CENT = Decimal("0.01")
MAX_QUANTITY = Decimal("99999999.99")  # what numeric(10, 2) can hold


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _never_raise(tool: Callable[..., dict]) -> Callable[..., dict]:
    """Turn any failure into the error dict the tool contract asks for.

    That covers database errors and anything else, such as a missing
    database URL. The transaction has already been rolled back by the
    connection helper when the exception gets here.
    """

    @functools.wraps(tool)
    def wrapper(*args: Any, **kwargs: Any) -> dict:
        try:
            return tool(*args, **kwargs)
        except Exception as exc:
            # Type only: the message can contain connection details.
            logger.error("%s failed: %s", tool.__name__, type(exc).__name__)
            return error("The order system is not available right now. Nothing was changed.")

    return wrapper


def _quantity(value: Any) -> Decimal | None:
    """Return a quantity as a Decimal with two places, or None if it is not usable."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        quantity = Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None
    if not quantity.is_finite() or quantity <= 0 or quantity > MAX_QUANTITY:
        return None
    return quantity


def _is_id(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < 2**31


def _plain(quantity: Decimal) -> str:
    """Format a quantity for a message: 3 instead of 3.00, 2.5 instead of 2.50."""
    return f"{quantity.normalize():f}"


def _find_product(conn: psycopg.Connection, name: Any) -> tuple[dict | None, str | None]:
    """Look a product up by name. Returns (row, None) or (None, error message).

    Only an exact name matches (ignoring case and outer spaces). Anything
    else gets suggestions back instead of a guess, because a price or an
    order for the wrong product is worse than one more question.
    """
    if not isinstance(name, str) or not name.strip():
        return None, "A product name is needed."
    wanted = name.strip().lower()
    rows = conn.execute(
        "SELECT p.id, p.name, p.unit, p.price, COALESCE(s.quantity, 0) AS available "
        "FROM products p LEFT JOIN stock s ON s.product_id = p.id ORDER BY p.id"
    ).fetchall()

    for row in rows:
        if row["name"].lower() == wanted:
            return row, None

    by_lower = {row["name"].lower(): row["name"] for row in rows}
    suggestions = [
        full
        for lower, full in by_lower.items()
        if len(wanted) >= 3 and (wanted in lower or lower in wanted)
    ]
    for close in difflib.get_close_matches(wanted, list(by_lower), n=3, cutoff=0.6):
        if by_lower[close] not in suggestions:
            suggestions.append(by_lower[close])

    message = f"No product is called '{name.strip()}'."
    if suggestions:
        message += (
            f" Did you mean: {', '.join(suggestions[:5])}?"
            " Check with the customer, then use the exact name."
        )
    return None, message


def _load_order(conn: psycopg.Connection, order_id: int) -> dict | None:
    """Return an order with its items and total as a JSON-safe dict, or None."""
    order = conn.execute(
        "SELECT id AS order_id, customer_id, status, delivery_slot_id, created_at "
        "FROM orders WHERE id = %s",
        (order_id,),
    ).fetchone()
    if order is None:
        return None
    items = conn.execute(
        "SELECT p.name AS product, p.unit, oi.quantity, oi.unit_price, "
        "       round(oi.quantity * oi.unit_price, 2) AS line_total "
        "FROM order_items oi JOIN products p ON p.id = oi.product_id "
        "WHERE oi.order_id = %s ORDER BY oi.product_id",
        (order_id,),
    ).fetchall()
    order["items"] = items
    order["total"] = sum((item["line_total"] for item in items), Decimal("0.00"))
    order["delivery"] = None
    if order["delivery_slot_id"] is not None:
        order["delivery"] = conn.execute(
            "SELECT slot_id, zone_name, postcode_prefix, day_of_week, time_window, fee "
            "FROM v_delivery_options WHERE slot_id = %s",
            (order["delivery_slot_id"],),
        ).fetchone()
    return to_jsonable(order)


def _lock_slot(conn: psycopg.Connection, slot_id: int) -> dict | None:
    """Return a delivery slot with its places left, holding a lock on it.

    The orders role may not update `delivery_slots`, so it cannot take a row
    lock there. An advisory lock on the slot id does the same job: two
    transactions that confirm onto the same slot go one after the other, and
    the second one sees the first one's booking.
    """
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (slot_id,))
    return conn.execute(
        "SELECT slot_id, zone_name, day_of_week, time_window, min_order, remaining "
        "FROM v_delivery_options WHERE slot_id = %s",
        (slot_id,),
    ).fetchone()


def _slot_name(slot: dict) -> str:
    return f"{slot['day_of_week'].capitalize()} {slot['time_window']} ({slot['zone_name']})"


def _lock_order(conn: psycopg.Connection, order_id: int) -> str | None:
    """Lock the order row until the transaction ends and return its status."""
    row = conn.execute(
        "SELECT status FROM orders WHERE id = %s FOR UPDATE", (order_id,)
    ).fetchone()
    return row["status"] if row else None


def _lock_stock(conn: psycopg.Connection, order_id: int) -> list[dict]:
    """Lock the stock rows of an order's items until the transaction ends.

    Rows are locked in product order every time, so two orders that share
    products cannot deadlock each other.
    """
    return conn.execute(
        "SELECT p.name AS product, oi.quantity AS wanted, s.quantity AS available "
        "FROM order_items oi "
        "JOIN products p ON p.id = oi.product_id "
        "JOIN stock s ON s.product_id = oi.product_id "
        "WHERE oi.order_id = %s ORDER BY oi.product_id FOR UPDATE OF s",
        (order_id,),
    ).fetchall()


def _move_stock(conn: psycopg.Connection, order_id: int, sign: int) -> None:
    """Take an order's items out of stock (sign -1) or put them back (sign +1)."""
    conn.execute(
        "UPDATE stock s SET quantity = s.quantity + %s * oi.quantity, updated_at = now() "
        "FROM order_items oi WHERE oi.order_id = %s AND s.product_id = oi.product_id",
        (sign, order_id),
    )


def _set_status(conn: psycopg.Connection, order_id: int, status: str) -> None:
    conn.execute("UPDATE orders SET status = %s WHERE id = %s", (status, order_id))


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------


@_never_raise
def get_price(product: str, quantity: float) -> dict:
    """Return the unit price and line total for a quantity of a product.

    Also says how much is in stock (`available`) and whether that covers the
    quantity asked for (`in_stock`). The product must be an exact product
    name; a near miss returns an error with suggestions.
    """
    wanted = _quantity(quantity)
    if wanted is None:
        return error("Quantity must be a number above zero.")
    with read_conn() as conn:
        row, problem = _find_product(conn, product)
    if row is None:
        return error(problem)
    return to_jsonable(
        {
            "product": row["name"],
            "unit": row["unit"],
            "unit_price": row["price"],
            "quantity": wanted,
            "line_total": (row["price"] * wanted).quantize(CENT, rounding=ROUND_HALF_UP),
            "available": row["available"],
            "in_stock": row["available"] >= wanted,
        }
    )


@_never_raise
def create_draft_order(customer_id: int, items: list[dict]) -> dict:
    """Create a draft order.

    Each item is `{"product": str, "quantity": number}`
    (see `farm.models.OrderItemInput`).

    A draft is not a confirmed order: it does not reserve or reduce stock.
    Returns the draft with its items, unit prices and total. If any item is
    wrong (unknown product, not enough stock) nothing is created.
    """
    if not _is_id(customer_id):
        return error("A valid customer id is needed.")
    if not isinstance(items, list) or not items:
        return error("An order needs at least one item.")

    wanted: list[tuple[str, Decimal]] = []
    for item in items:
        try:
            parsed = OrderItemInput.model_validate(item)
        except ValidationError:
            return error("Each item needs a product name and a quantity above zero.")
        quantity = _quantity(parsed.quantity)
        if quantity is None:
            return error(f"The quantity for '{parsed.product}' must be a number above zero.")
        wanted.append((parsed.product, quantity))

    with orders_conn() as conn:
        customer = conn.execute(
            "SELECT 1 FROM customers WHERE id = %s", (customer_id,)
        ).fetchone()
        if customer is None:
            return error(f"There is no customer with id {customer_id}.")

        # product id -> [product row, total quantity]; the same product
        # listed twice becomes one line.
        lines: dict[int, list] = {}
        for name, quantity in wanted:
            row, problem = _find_product(conn, name)
            if row is None:
                return error(problem)
            if row["id"] in lines:
                lines[row["id"]][1] += quantity
            else:
                lines[row["id"]] = [row, quantity]

        for row, quantity in lines.values():
            if row["available"] <= 0:
                return error(f"{row['name']} is out of stock.")
            if quantity > row["available"]:
                return error(
                    f"Not enough {row['name']} in stock: {_plain(quantity)} asked for, "
                    f"{_plain(row['available'])} available."
                )

        order_id = conn.execute(
            "INSERT INTO orders (customer_id, status) VALUES (%s, 'draft') RETURNING id",
            (customer_id,),
        ).fetchone()["id"]
        for row, quantity in lines.values():
            conn.execute(
                "INSERT INTO order_items (order_id, product_id, quantity, unit_price) "
                "VALUES (%s, %s, %s, %s)",
                (order_id, row["id"], quantity, row["price"]),
            )
        return _load_order(conn, order_id)


@_never_raise
def confirm_order(order_id: int) -> dict:
    """Confirm a draft order, re-checking and decrementing stock in one transaction.

    Only a draft can be confirmed. If any item is short of stock the order
    stays a draft and no stock is taken. Returns the confirmed order.
    """
    if not _is_id(order_id):
        return error("A valid order id is needed.")
    with orders_conn() as conn:
        status = _lock_order(conn, order_id)
        if status is None:
            return error(f"There is no order with id {order_id}.")
        if status == "confirmed":
            return error(f"Order {order_id} is already confirmed.")
        if status != "draft":
            return error(f"Order {order_id} is {status} and cannot be confirmed.")

        lines = _lock_stock(conn, order_id)
        if not lines:
            return error(f"Order {order_id} has no items.")
        short = [line for line in lines if line["wanted"] > line["available"]]
        if short:
            details = "; ".join(
                f"{line['product']}: {_plain(line['wanted'])} ordered, "
                f"{_plain(line['available'])} available"
                for line in short
            )
            return error(
                f"Not enough stock to confirm order {order_id} ({details}). "
                "The order is still a draft and no stock was taken."
            )

        slot_id = conn.execute(
            "SELECT delivery_slot_id FROM orders WHERE id = %s", (order_id,)
        ).fetchone()["delivery_slot_id"]
        if slot_id is not None:
            slot = _lock_slot(conn, slot_id)
            if slot["remaining"] <= 0:
                return error(
                    f"The delivery slot {_slot_name(slot)} is now full, so order "
                    f"{order_id} was not confirmed. It is still a draft and no stock "
                    "was taken. Choose another slot, then confirm again."
                )

        _move_stock(conn, order_id, -1)
        _set_status(conn, order_id, "confirmed")
        return _load_order(conn, order_id)


@_never_raise
def cancel_order(order_id: int) -> dict:
    """Cancel an order.

    A draft is simply cancelled. A confirmed order is cancelled and its items
    go back into stock, in one transaction. Returns the cancelled order.
    """
    if not _is_id(order_id):
        return error("A valid order id is needed.")
    with orders_conn() as conn:
        status = _lock_order(conn, order_id)
        if status is None:
            return error(f"There is no order with id {order_id}.")
        if status == "cancelled":
            return error(f"Order {order_id} is already cancelled.")
        if status == "confirmed":
            _lock_stock(conn, order_id)
            _move_stock(conn, order_id, +1)
        _set_status(conn, order_id, "cancelled")
        return _load_order(conn, order_id)


@_never_raise
def get_order(order_id: int) -> dict:
    """Return an order with its items, status and total."""
    if not _is_id(order_id):
        return error("A valid order id is needed.")
    with read_conn() as conn:
        order = _load_order(conn, order_id)
    if order is None:
        return error(f"There is no order with id {order_id}.")
    return order


@_never_raise
def set_delivery_slot(order_id: int, slot_id: int) -> dict:
    """Save a delivery slot on a draft order, or move the draft to another slot.

    `slot_id` comes from the delivery tools. The slot must have a place left
    and the order total must reach the zone's minimum order; otherwise
    nothing changes and the error says why. Returns the order, whose
    `delivery` field describes the slot.
    """
    if not _is_id(order_id):
        return error("A valid order id is needed.")
    if not _is_id(slot_id):
        return error("A valid slot id is needed. Get one from the delivery options.")
    with orders_conn() as conn:
        status = _lock_order(conn, order_id)
        if status is None:
            return error(f"There is no order with id {order_id}.")
        if status != "draft":
            return error(
                f"Order {order_id} is {status}. A delivery slot can only be set on a draft."
            )

        slot = _lock_slot(conn, slot_id)
        if slot is None:
            return error(f"There is no delivery slot with id {slot_id}.")
        if slot["remaining"] <= 0:
            return error(
                f"The delivery slot {_slot_name(slot)} is full. Choose another slot."
            )

        total = Decimal(str(_load_order(conn, order_id)["total"]))
        shortfall = slot["min_order"] - total
        if shortfall > 0:
            return error(
                f"Order {order_id} totals ${total:.2f}, below the ${slot['min_order']:.2f} "
                f"minimum for delivery to {slot['zone_name']}. "
                f"Add ${shortfall:.2f} more to have it delivered."
            )

        conn.execute(
            "UPDATE orders SET delivery_slot_id = %s WHERE id = %s", (slot_id, order_id)
        )
        return _load_order(conn, order_id)
