"""Shared shapes and helpers for the tools.

The contract every tool follows (CLAUDE.md, "Interfaces"):

- A tool returns a JSON-serializable dict.
- A tool that fails returns `error("...")`. It never raises to the model.
"""

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

OrderStatus = Literal["draft", "confirmed", "cancelled"]

DAYS_OF_WEEK = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)


class OrderItemInput(BaseModel):
    """One line of `create_draft_order(customer_id, items)`."""

    product: str = Field(min_length=1, description="Product name, for example 'Tomatoes'.")
    quantity: float = Field(gt=0, description="How many units of the product.")


def error(message: str) -> dict:
    """Build the error dict every tool returns when something goes wrong."""
    return {"error": message}


def is_error(result: Any) -> bool:
    """True when a tool result is an error dict."""
    return isinstance(result, dict) and "error" in result


def to_jsonable(value: Any) -> Any:
    """Convert a database row (or anything nested in one) to JSON-safe types.

    Decimal becomes float rounded to cents, dates and times become ISO strings.
    """
    if isinstance(value, Decimal):
        return round(float(value), 2)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    return value
