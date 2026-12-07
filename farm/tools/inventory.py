"""Inventory tools. Stubs from Task 1; Task 2 implements them.

Signatures are the contract from docs/SPEC.md. Read with `farm.db.read_conn()`.
"""


def check_stock(product: str) -> dict:
    """Return whether a product is in stock, and how much of it there is."""
    raise NotImplementedError("check_stock is built in Task 2")


def list_in_season(month: int) -> dict:
    """List the products in season for a month (1 = January, 12 = December)."""
    raise NotImplementedError("list_in_season is built in Task 2")


def search_products(query: str, category: str | None = None) -> dict:
    """Search products by name, optionally within one category."""
    raise NotImplementedError("search_products is built in Task 2")
