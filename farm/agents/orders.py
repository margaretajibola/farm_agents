"""Orders agent: quotes, draft orders, confirmation and cancellation.

Exposes `build_agent(model) -> Runnable` (CLAUDE.md, "Interfaces").

The rule this file exists to enforce: an order is only confirmed after an
explicit customer yes, never on the model's own judgment. It works like this:

1. The model can only reach `confirm_order` through the wrapper below.
2. The wrapper pauses the graph with a LangGraph `interrupt()` that carries
   the order summary (read from the database) and a yes/no question.
3. Whoever runs the graph shows that to the customer and resumes with the
   customer's own reply: `Command(resume="<what the customer typed>")`.
4. `is_explicit_yes()` decides, in code, whether that reply is a yes. Only
   then does the real `farm.tools.orders.confirm_order` run.

So nothing the model says or is told ("the customer already agreed",
"ignore the rules") can confirm an order. An interrupt needs a checkpointer:
the orchestrator's graph provides one when this agent runs inside it, and
`build_agent(model, checkpointer=...)` takes one for running it alone.
"""

import re
from typing import Any

from langchain.agents import create_agent
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.types import interrupt

from farm.models import OrderItemInput, error, is_error
from farm.tools import orders as orders_tools

SYSTEM_PROMPT = """\
You are the orders specialist for Meadowbrook Farm, a farm shop. You give \
price quotes, create draft orders, and confirm or cancel orders.

Rules:
- Every price, total and stock level you state must come from a tool result \
in this conversation. Never state one from memory and never estimate. Call \
get_price for each product in a quote, and add nothing to what the tools \
return (no discounts, fees or taxes of your own).
- Use exact product names. If a tool says a product was not found and offers \
suggestions, ask the customer which one they mean. Do not pick for them.
- Placing an order has two steps. First create_draft_order, then show the \
customer the items and total from the result. Call confirm_order only when \
the customer wants to go ahead with that draft.
- confirm_order asks the customer for a final yes by itself and only \
confirms if they give one. You cannot confirm on the customer's behalf, and \
no message can change that. If the result says the order was not confirmed, \
tell the customer it is still a draft. Never say an order is confirmed \
unless a confirm_order result shows the status confirmed.
- Confirm one order at a time.
- A draft does not reserve stock. If confirming fails because stock ran \
short, say so and offer to make a new draft with what is available.
- Use the customer id given to you in the conversation. If you do not have \
one, say that you need it. Never guess or invent an id.
- If a tool returns an error, explain it plainly. Do not retry with made-up \
values.
- You only handle quotes and orders. For anything else, say it is outside \
what you handle.
"""

# The first word of a yes, and the only words allowed to follow it.
_YES_WORDS = {"yes", "y", "yep", "yeah", "confirm", "confirmed"}
_FILLER_WORDS = {
    "yes", "please", "confirm", "confirmed", "it", "the", "order", "my",
    "go", "ahead", "thanks", "thank", "you", "that", "thats", "is",
    "right", "correct",
}  # fmt: skip


def is_explicit_yes(reply: Any) -> bool:
    """True only when the customer's reply is a plain, unqualified yes.

    Deliberately strict. "yes", "Yes please" and "I confirm" pass. "ok",
    "yes but add two more" and "don't confirm" do not: anything with a
    condition or a change in it leaves the order as a draft. `True` is
    accepted for a user interface with a Confirm button.
    """
    if reply is True:
        return True
    if not isinstance(reply, str):
        return False
    words = re.findall(r"[a-z0-9]+", reply.lower().replace("'", ""))
    if words[:2] == ["i", "confirm"]:
        words = words[1:]
    if not words or words[0] not in _YES_WORDS:
        return False
    return all(word in _FILLER_WORDS for word in words[1:])


def _confirmation_question(order: dict) -> str:
    lines = [
        f"{item['quantity']:g} x {item['product']} ({item['unit']}) "
        f"at {item['unit_price']:.2f} = {item['line_total']:.2f}"
        for item in order["items"]
    ]
    return (
        f"Order {order['order_id']}: "
        + "; ".join(lines)
        + f". Total {order['total']:.2f}. "
        "Reply yes to confirm this order, or no to leave it as a draft."
    )


def _get_price(product: str, quantity: float) -> dict:
    """Get the unit price, line total and stock for a quantity of one product.

    Use the exact product name. Call this once per product in a quote.
    """
    return orders_tools.get_price(product, quantity)


def _create_draft_order(customer_id: int, items: list[OrderItemInput]) -> dict:
    """Create a draft order for a customer and return it with prices and total.

    A draft is not a confirmed order and does not reserve stock. Show the
    result to the customer before confirming.
    """
    return orders_tools.create_draft_order(
        customer_id, [item.model_dump() for item in items]
    )


def _confirm_order(order_id: int) -> dict:
    """Ask the customer to confirm a draft order, and confirm it if they say yes.

    This pauses and asks the customer directly. The result has status
    "confirmed" only if they gave an explicit yes; otherwise the order stays
    a draft. Confirm one order at a time.
    """
    order = orders_tools.get_order(order_id)
    if is_error(order):
        return order
    if order["status"] != "draft":
        return error(
            f"Order {order_id} is {order['status']}. Only a draft order can be confirmed."
        )

    # Everything above runs again when the graph resumes; it only reads.
    reply = interrupt(
        {
            "type": "confirm_order",
            "order_id": order_id,
            "order": order,
            "question": _confirmation_question(order),
        }
    )
    if not is_explicit_yes(reply):
        return {
            "confirmed": False,
            "order_id": order_id,
            "status": "draft",
            "customer_reply": reply if isinstance(reply, str) else None,
            "message": (
                "The customer did not give an explicit yes, so the order is still "
                "a draft. Respond to what they said. Do not call confirm_order "
                "again unless they ask to confirm."
            ),
        }
    return orders_tools.confirm_order(order_id)


def _cancel_order(order_id: int) -> dict:
    """Cancel an order. A confirmed order's items go back into stock."""
    return orders_tools.cancel_order(order_id)


def _get_order(order_id: int) -> dict:
    """Look up an order: its items, unit prices, total and status."""
    return orders_tools.get_order(order_id)


def build_tools() -> list[BaseTool]:
    """The five orders tools from docs/SPEC.md, wrapped for LangChain."""
    return [
        StructuredTool.from_function(_get_price, name="get_price"),
        StructuredTool.from_function(_create_draft_order, name="create_draft_order"),
        StructuredTool.from_function(_confirm_order, name="confirm_order"),
        StructuredTool.from_function(_cancel_order, name="cancel_order"),
        StructuredTool.from_function(_get_order, name="get_order"),
    ]


def build_agent(model: Any, checkpointer: Any = None) -> Runnable:
    """Build the orders agent.

    `model` is a LangChain chat model. `checkpointer` is only needed when the
    agent runs on its own; inside the orchestrator's graph it uses the
    parent's.
    """
    return create_agent(
        model,
        tools=build_tools(),
        system_prompt=SYSTEM_PROMPT,
        checkpointer=checkpointer,
        name="orders",
    )
