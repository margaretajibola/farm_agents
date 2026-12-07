"""Inventory tools: stock, seasons and product search.

Signatures are the contract from docs/SPEC.md. Every read goes through
`farm.db.read_conn()` (the `farm_readonly` role). Product names are matched
forgivingly (case, spacing, plurals and typos like "tomatos") in Python, so
the schema needs no extension.
"""

import calendar
import functools
import re
from collections.abc import Callable
from difflib import SequenceMatcher, get_close_matches

from farm.db import read_conn
from farm.models import error, to_jsonable

# A name scoring at least this is a match. 1.0 is exact or a whole word.
MATCH_CUTOFF = 0.75
# Names scoring within this of the best match count as equally likely.
AMBIGUITY_MARGIN = 0.1
MAX_SUGGESTIONS = 5

PRODUCTS_QUERY = """
    SELECT p.name, p.category, p.unit, p.price, p.seasonal, p.season_months,
           COALESCE(s.quantity, 0) AS quantity
    FROM products p
    LEFT JOIN stock s ON s.product_id = p.id
    ORDER BY p.name
"""


def _never_raise(tool: Callable[..., dict]) -> Callable[..., dict]:
    """Turn any unexpected failure into an error dict for the model."""

    @functools.wraps(tool)
    def wrapper(*args, **kwargs) -> dict:
        try:
            return tool(*args, **kwargs)
        except Exception:
            return error("The inventory is not available right now. Please try again.")

    return wrapper


def _load_products() -> list[dict]:
    with read_conn() as conn:
        rows = conn.execute(PRODUCTS_QUERY).fetchall()
    return [_describe(row) for row in rows]


def _describe(row: dict) -> dict:
    product = to_jsonable(row)
    product["in_stock"] = product["quantity"] > 0
    return product


def _normalize(text: str) -> str:
    return " ".join(text.lower().split())


def _score(query: str, name: str) -> float:
    """How well `query` matches a product name, from 0 to 1."""
    name = _normalize(name)
    if query in name:
        return 1.0
    words = re.split(r"[\s-]+", name)
    return max(SequenceMatcher(None, query, part).ratio() for part in [name, *words])


def _matches(query: str, products: list[dict]) -> list[tuple[float, dict]]:
    """Products matching `query`, best first."""
    scored = [(_score(query, p["name"]), p) for p in products]
    found = [(score, p) for score, p in scored if score >= MATCH_CUTOFF]
    return sorted(found, key=lambda pair: (-pair[0], pair[1]["name"]))


@_never_raise
def check_stock(product: str) -> dict:
    """Check whether one product is in stock, and how much there is.

    Give the product name as the customer said it, for example "tomatoes" or
    "tomatos". Returns the matched product's name, category, unit, price per
    unit, quantity in stock, in_stock, and the months it is in season (empty
    means all year). An out-of-stock product is a normal answer with in_stock
    false. If the name matches several products, returns an error with
    `suggestions` so you can ask the customer which one they mean.
    """
    query = _normalize(product or "")
    if not query:
        return error("Please give a product name.")

    products = _load_products()
    exact = [p for p in products if _normalize(p["name"]) == query]
    if exact:
        return {**exact[0], "searched_for": product}

    found = _matches(query, products)
    if not found:
        return error(f"We don't sell anything called '{product}'.")
    best = found[0][0]
    likely = [p for score, p in found if score >= best - AMBIGUITY_MARGIN]
    if len(likely) > 1:
        return {
            "error": f"'{product}' could mean more than one product. Ask which one.",
            "suggestions": [p["name"] for p in likely[:MAX_SUGGESTIONS]],
        }
    return {**likely[0], "searched_for": product}


@_never_raise
def list_in_season(month: int) -> dict:
    """List the seasonal products in season for a month (1 = January, 12 = December).

    Products sold all year are not included. Each product has its price, unit,
    quantity and in_stock, because an in-season product can still be sold out.
    """
    if isinstance(month, bool) or not isinstance(month, int) or not 1 <= month <= 12:
        return error("Month must be a whole number from 1 (January) to 12 (December).")

    products = [
        p for p in _load_products() if p["seasonal"] and month in p["season_months"]
    ]
    return {
        "month": month,
        "month_name": calendar.month_name[month],
        "products": products,
    }


@_never_raise
def search_products(query: str, category: str | None = None) -> dict:
    """Search products by name, optionally within one category.

    `query` can be part of a name or a misspelling ("egg", "chese"). Leave it
    empty with a category (for example "dairy") to list that whole category,
    or leave both empty to list everything. Each product has its category,
    unit, price, quantity and in_stock. No match gives an empty list.
    """
    products = _load_products()

    if category and category.strip():
        categories = sorted({p["category"] for p in products})
        wanted = get_close_matches(_normalize(category), categories, n=1, cutoff=0.8)
        if not wanted:
            return error(
                f"Unknown category '{category}'. Categories are: {', '.join(categories)}."
            )
        products = [p for p in products if p["category"] == wanted[0]]

    text = _normalize(query or "")
    if text:
        products = [p for _, p in _matches(text, products)]
    return {"query": query, "category": category, "products": products}
