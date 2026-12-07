"""Orders tools. Stubs from Task 1; Task 4 implements them.

Signatures are the contract from docs/SPEC.md. These are the only tools that
may use `farm.db.orders_conn()`.
"""


def get_price(product: str, quantity: float) -> dict:
    """Return the unit price and line total for a quantity of a product."""
    raise NotImplementedError("get_price is built in Task 4")


def create_draft_order(customer_id: int, items: list[dict]) -> dict:
    """Create a draft order.

    Each item is `{"product": str, "quantity": number}`
    (see `farm.models.OrderItemInput`).
    """
    raise NotImplementedError("create_draft_order is built in Task 4")


def confirm_order(order_id: int) -> dict:
    """Confirm a draft order, re-checking and decrementing stock in one transaction."""
    raise NotImplementedError("confirm_order is built in Task 4")


def cancel_order(order_id: int) -> dict:
    """Cancel an order."""
    raise NotImplementedError("cancel_order is built in Task 4")


def get_order(order_id: int) -> dict:
    """Return an order with its items, status and total."""
    raise NotImplementedError("get_order is built in Task 4")
