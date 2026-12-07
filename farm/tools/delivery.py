"""Delivery tools. Stubs from Task 1; Task 3 implements them.

Signatures are the contract from docs/SPEC.md. Read with `farm.db.read_conn()`.
"""


def get_delivery_options(postcode: str) -> dict:
    """Return the delivery zone and time slots for a postcode."""
    raise NotImplementedError("get_delivery_options is built in Task 3")


def check_slot(zone_id: int, day: str) -> dict:
    """Return whether a zone has delivery space left on a day of the week."""
    raise NotImplementedError("check_slot is built in Task 3")


def delivery_fee(postcode: str, order_total: float) -> dict:
    """Return the delivery fee for a postcode and whether the order meets the minimum."""
    raise NotImplementedError("delivery_fee is built in Task 3")
