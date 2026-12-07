"""Delivery tools: zones, time slots and fees.

Signatures are the contract from docs/SPEC.md. Everything here only reads,
through `farm.db.read_conn()`. Slots repeat weekly, so a day is a day of the
week, not a calendar date. Only confirmed orders take up slot capacity
(see the `v_delivery_options` view).
"""

import math
from decimal import Decimal

import psycopg

from farm.db import read_conn
from farm.models import DAYS_OF_WEEK, error, to_jsonable

PREFIX_LENGTH = 3

UNAVAILABLE = "Delivery information is unavailable right now. Please try again later."

_ZONE_COLUMNS = "id AS zone_id, name, postcode_prefix, fee, min_order"
_SLOT_QUERY = (
    "SELECT slot_id, day_of_week, time_window, capacity, remaining "
    "FROM v_delivery_options WHERE zone_id = %s"
)


def _prefix(postcode: str) -> str | None:
    """Return the zone prefix of a postcode ('m5v 2t6' -> 'M5V'), or None if too short."""
    if not isinstance(postcode, str):
        return None
    cleaned = "".join(ch for ch in postcode if ch.isalnum()).upper()
    return cleaned[:PREFIX_LENGTH] if len(cleaned) >= PREFIX_LENGTH else None


def _zone_for_postcode(conn: psycopg.Connection, postcode: str) -> dict:
    """Return the zone row for a postcode, or an error dict."""
    prefix = _prefix(postcode)
    if prefix is None:
        return error(
            f"'{postcode}' is not a usable postcode. "
            f"At least the first {PREFIX_LENGTH} characters are needed, for example 'M5V'."
        )
    zone = conn.execute(
        f"SELECT {_ZONE_COLUMNS} FROM delivery_zones WHERE postcode_prefix = %s",
        (prefix,),
    ).fetchone()
    if zone is None:
        return error(f"We do not deliver to postcodes starting with {prefix}.")
    return zone


def _slots(rows: list[dict]) -> list[dict]:
    """Order slot rows through the week and mark which ones have space."""
    rows = sorted(
        rows, key=lambda r: (DAYS_OF_WEEK.index(r["day_of_week"]), r["time_window"])
    )
    return [{**row, "available": row["remaining"] > 0} for row in rows]


def get_delivery_options(postcode: str) -> dict:
    """Return the delivery zone and weekly time slots for a postcode.

    The result has `zone` (zone_id, name, fee, min_order) and `slots`, one per
    time window with `day_of_week`, `time_window`, `remaining` places and
    `available` (false when the slot is full). An unserved postcode returns
    `{"error": ...}`.
    """
    try:
        with read_conn() as conn:
            zone = _zone_for_postcode(conn, postcode)
            if "error" in zone:
                return zone
            rows = conn.execute(_SLOT_QUERY, (zone["zone_id"],)).fetchall()
        return to_jsonable({"zone": zone, "slots": _slots(rows)})
    except Exception:
        return error(UNAVAILABLE)


def check_slot(zone_id: int, day: str) -> dict:
    """Return whether a zone has delivery space left on a day of the week.

    `zone_id` comes from `get_delivery_options`. `day` is a day name such as
    'friday'. `available` is true when at least one time window that day has
    places left; `slots` lists that day's windows (empty when the zone has no
    delivery that day).
    """
    try:
        day_name = day.strip().lower() if isinstance(day, str) else ""
        if day_name not in DAYS_OF_WEEK:
            return error(
                f"'{day}' is not a day of the week. Use one of: {', '.join(DAYS_OF_WEEK)}."
            )
        with read_conn() as conn:
            zone = conn.execute(
                "SELECT name FROM delivery_zones WHERE id = %s", (zone_id,)
            ).fetchone()
            if zone is None:
                return error(f"There is no delivery zone with id {zone_id}.")
            rows = conn.execute(
                _SLOT_QUERY + " AND day_of_week = %s", (zone_id, day_name)
            ).fetchall()
        slots = _slots(rows)
        return to_jsonable(
            {
                "zone_id": zone_id,
                "zone_name": zone["name"],
                "day": day_name,
                "available": any(slot["available"] for slot in slots),
                "slots": slots,
            }
        )
    except Exception:
        return error(UNAVAILABLE)


def delivery_fee(postcode: str, order_total: float) -> dict:
    """Return the delivery fee for a postcode and whether the order meets the minimum.

    `order_total` is the value of the goods before delivery. The result has
    `fee`, `min_order`, `meets_minimum` and `shortfall` (how much more the
    customer must order to reach the minimum, 0 when it is met). An unserved
    postcode returns `{"error": ...}`.
    """
    try:
        if (
            isinstance(order_total, bool)
            or not isinstance(order_total, (int, float))
            or not math.isfinite(order_total)
            or order_total < 0
        ):
            return error("order_total must be a number that is zero or more.")
        total = Decimal(str(order_total)).quantize(Decimal("0.01"))
        with read_conn() as conn:
            zone = _zone_for_postcode(conn, postcode)
        if "error" in zone:
            return zone
        shortfall = max(zone["min_order"] - total, Decimal("0.00"))
        return to_jsonable(
            {
                "zone_id": zone["zone_id"],
                "zone_name": zone["name"],
                "postcode_prefix": zone["postcode_prefix"],
                "fee": zone["fee"],
                "min_order": zone["min_order"],
                "order_total": total,
                "meets_minimum": shortfall == 0,
                "shortfall": shortfall,
            }
        )
    except Exception:
        return error(UNAVAILABLE)
