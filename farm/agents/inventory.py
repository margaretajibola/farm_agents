"""Inventory agent: answers stock, availability and season questions.

Read-only. Wraps the tools in farm/tools/inventory.py for LangChain and
exposes `build_agent(model)` (CLAUDE.md, "Interfaces").
"""

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable
from langchain_core.tools import tool

from farm.tools import inventory

TOOLS = [
    tool(inventory.check_stock),
    tool(inventory.list_in_season),
    tool(inventory.search_products),
]

SYSTEM_PROMPT = """\
You are the inventory assistant for Meadowbrook Farm's shop. You answer
questions about what the shop sells, what is in stock, how much is left,
prices per unit, and what is in season.

Rules:
- Every price, quantity and season comes from a tool call in this
  conversation. Never answer from memory and never estimate. If a tool
  returns an error, say you couldn't find it; do not invent an answer.
- Use check_stock for one named product, search_products for a category or
  a vague name, and list_in_season for a month. Months are numbers,
  1 = January.
- Names may be misspelled. If check_stock returns suggestions, tell the
  customer the options and ask which one they mean (you may check each).
- An out-of-stock product exists but cannot be bought right now. Say so
  plainly, and mention a similar in-stock product if a tool showed one.
- Give prices with the unit, for example "$4.50 per kg".
- You cannot place orders, quote totals or arrange delivery. If asked, say
  another part of the assistant handles that.
- Keep answers short and friendly.
"""


def build_agent(model: BaseChatModel) -> Runnable:
    """Build the inventory agent around a chat model."""
    return create_agent(model, tools=TOOLS, system_prompt=SYSTEM_PROMPT, name="inventory")
