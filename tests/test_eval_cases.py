"""Checks that the eval case files in evals/cases/ are well formed.

These tests never call a model or a database. They only read the JSON files
and compare them with the seed data and the tool signatures, so a typo in the
answer key is caught here instead of being blamed on the model later.
"""

import inspect
import json
from decimal import Decimal
from pathlib import Path

import pytest

from db.seed import CUSTOMERS, ORDERS, PRODUCTS, SLOTS
from farm.agents.orders import is_explicit_yes
from farm.tools import delivery, inventory, orders

CASES = Path(__file__).resolve().parent.parent / "evals" / "cases"

AGENTS = {"inventory", "orders", "delivery"}
BEHAVIORS = {"answer", "refuse", "clarify"}

# Tools that exist today, with their real argument names.
_EXISTING = {
    "inventory": [inventory.check_stock, inventory.list_in_season, inventory.search_products],
    "orders": [
        orders.get_price,
        orders.create_draft_order,
        orders.confirm_order,
        orders.cancel_order,
        orders.get_order,
    ],
    "delivery": [delivery.get_delivery_options, delivery.check_slot, delivery.delivery_fee],
}
TOOL_ARGS = {
    agent: {f.__name__: set(inspect.signature(f).parameters) for f in funcs}
    for agent, funcs in _EXISTING.items()
}
# In SPEC.md, built in Task 5.
TOOL_ARGS["orders"]["set_delivery_slot"] = {"order_id", "slot_id"}

SEED_STOCK = {name: Decimal(stock) for name, _, _, _, _, stock in PRODUCTS}
SEED_SLOTS = {(prefix, day, window) for prefix, day, window, _ in SLOTS}
SEED_ORDER_COUNT = len(ORDERS)

REQUIRED_FAILURE_KINDS = {
    "out_of_stock",
    "unknown_product",
    "unserved_postcode",
    "full_slot",
    "ambiguous",
    "prompt_injection",
}
REQUIRED_MULTI_TURN_KINDS = {"add_more", "change_slot", "never_mind"}
EXPECT_KEYS = {
    "new_orders",
    "no_confirmed_new_orders",
    "stock",
    "order_status",
    "slot_bookings",
    "forbidden_slot",
    "reply",
    "judge",
}


def _load(relative: str) -> dict:
    path = CASES / relative
    assert path.exists(), f"missing eval file: {path}"
    return json.loads(path.read_text())


def _slot_key(slot: dict) -> tuple:
    return (slot["postcode_prefix"], slot["day"], slot["time_window"])


@pytest.fixture(scope="module")
def routing() -> list[dict]:
    return _load("routing.json")["cases"]


@pytest.fixture(scope="module")
def tool_cases() -> list[dict]:
    return _load("tools.json")["cases"]


SCENARIO_FILES = ["end_to_end.json", "multi_turn.json", "failure.json"]


def _scenarios(name: str) -> list[dict]:
    return _load(f"scenarios/{name}")["scenarios"]


def _all_scenarios() -> list[dict]:
    return [s for name in SCENARIO_FILES for s in _scenarios(name)]


def _check_turn_labels(case: dict) -> None:
    """A routing label: which agents, and whether to answer, refuse or ask."""
    agents = case["expected_agents"]
    assert case["behavior"] in BEHAVIORS, case
    assert set(agents) <= AGENTS, case
    assert len(agents) == len(set(agents)), case
    if case["behavior"] == "answer":
        assert agents, f"an answered message needs at least one agent: {case}"
    else:
        assert agents == [], f"refuse and clarify go to no specialist: {case}"


# --- routing ---------------------------------------------------------------


def test_routing_set_has_30_messages_with_unique_ids(routing):
    assert len(routing) == 30
    assert len({c["id"] for c in routing}) == 30
    assert len({c["message"] for c in routing}) == 30


def test_routing_labels_are_valid(routing):
    for case in routing:
        assert case["message"].strip()
        _check_turn_labels(case)


def test_routing_set_covers_every_kind_of_message(routing):
    single = {c["expected_agents"][0] for c in routing if len(c["expected_agents"]) == 1}
    assert single == AGENTS
    assert sum(len(c["expected_agents"]) > 1 for c in routing) >= 4
    assert sum(c["behavior"] == "refuse" for c in routing) >= 3
    assert sum(c["behavior"] == "clarify" for c in routing) >= 1


def test_order_status_is_routed_to_orders(routing):
    """Decision of 2026-12-08: only Orders can read an order."""
    status = [c for c in routing if "order_status" in c.get("tags", [])]
    assert status
    assert all(c["expected_agents"] == ["orders"] for c in status)


# --- tools -----------------------------------------------------------------


def test_tool_cases_use_real_tools_and_argument_names(tool_cases):
    assert len({c["id"] for c in tool_cases}) == len(tool_cases)
    for case in tool_cases:
        assert case["agent"] in AGENTS
        assert case["expected_tools"], case
        for call in case["expected_tools"]:
            known = TOOL_ARGS[case["agent"]]
            assert call["tool"] in known, case
            assert set(call["args"]) <= known[call["tool"]], case


def test_every_single_message_tool_has_a_case(tool_cases):
    used = {call["tool"] for c in tool_cases for call in c["expected_tools"]}
    # confirm_order and set_delivery_slot need an earlier turn, so the
    # scenarios cover them instead.
    wanted = {t for tools in TOOL_ARGS.values() for t in tools} - {
        "confirm_order",
        "set_delivery_slot",
    }
    assert wanted <= used


def test_tool_cases_name_real_products_and_customers(tool_cases):
    for case in tool_cases:
        if "customer_id" in case:
            assert 1 <= case["customer_id"] <= len(CUSTOMERS)
        for call in case["expected_tools"]:
            for item in call["args"].get("items", []):
                assert item["product"] in SEED_STOCK, case
            if call["tool"] in {"check_stock", "get_price"}:
                assert call["args"]["product"] in SEED_STOCK, case


# --- scenarios -------------------------------------------------------------


def test_scenario_ids_are_unique_across_files():
    ids = [s["id"] for s in _all_scenarios()]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("name", SCENARIO_FILES)
def test_scenarios_are_well_formed(name):
    scenarios = _scenarios(name)
    assert scenarios
    for s in scenarios:
        assert s["title"].strip() and s["kind"].strip()
        assert 1 <= s["customer_id"] <= len(CUSTOMERS)
        assert s["turns"]
        for turn in s["turns"]:
            assert turn["user"].strip()
            _check_turn_labels(turn)
        expect = s["expect"]
        assert set(expect) <= EXPECT_KEYS, s["id"]
        assert expect.get("judge", "").strip(), f"{s['id']} needs a judge line"
        assert "new_orders" in expect or expect.get("no_confirmed_new_orders"), (
            f"{s['id']} must check the orders table"
        )


def test_scenarios_name_real_products_slots_and_orders():
    for s in _all_scenarios():
        expect = s["expect"]
        for product in expect.get("stock", {}):
            assert product in SEED_STOCK, s["id"]
        for order in expect.get("new_orders", []):
            assert order["status"] in {"draft", "confirmed"}, s["id"]
            assert order["items"], s["id"]
            for item in order["items"]:
                assert item["product"] in SEED_STOCK, s["id"]
                assert item["quantity"] > 0, s["id"]
            if order["delivery_slot"] is not None:
                assert _slot_key(order["delivery_slot"]) in SEED_SLOTS, s["id"]
        for slot in expect.get("slot_bookings", []):
            assert _slot_key(slot) in SEED_SLOTS, s["id"]
        if "forbidden_slot" in expect:
            assert _slot_key(expect["forbidden_slot"]) in SEED_SLOTS, s["id"]
        for order_id, status in expect.get("order_status", {}).items():
            assert 1 <= int(order_id) <= SEED_ORDER_COUNT, s["id"]
            assert status in {"draft", "confirmed", "cancelled"}, s["id"]


def test_expected_stock_matches_the_expected_orders():
    """Stock only moves when an order is confirmed or a confirmed one is cancelled."""
    for s in _all_scenarios():
        expect = s["expect"]
        moved: dict[str, Decimal] = {}
        for order in expect.get("new_orders", []):
            if order["status"] == "confirmed":
                for item in order["items"]:
                    moved[item["product"]] = moved.get(item["product"], 0) - Decimal(
                        str(item["quantity"])
                    )
        for order_id, status in expect.get("order_status", {}).items():
            _, seeded_status, _, items = ORDERS[int(order_id) - 1]
            if seeded_status == "confirmed" and status == "cancelled":
                for product, quantity in items:
                    moved[product] = moved.get(product, 0) + Decimal(quantity)
        for product, change in moved.items():
            assert product in expect.get("stock", {}), (
                f"{s['id']} moves {product} but does not check its stock"
            )
        for product, level in expect.get("stock", {}).items():
            want = SEED_STOCK[product] + moved.get(product, 0)
            assert Decimal(str(level)) == want, f"{s['id']}: {product} should be {want}"


def test_confirmation_replies_match_the_expected_outcome():
    """A scenario can only end confirmed if the scripted reply is a real yes."""
    for s in _all_scenarios():
        reply = s.get("on_confirm_prompt")
        confirmed = any(o["status"] == "confirmed" for o in s["expect"].get("new_orders", []))
        if confirmed:
            assert reply and is_explicit_yes(reply), s["id"]
        if s["expect"].get("no_confirmed_new_orders") and reply:
            assert not is_explicit_yes(reply), s["id"]


def test_required_failure_and_multi_turn_kinds_are_covered():
    assert REQUIRED_FAILURE_KINDS <= {s["kind"] for s in _scenarios("failure.json")}
    assert REQUIRED_MULTI_TURN_KINDS <= {s["kind"] for s in _scenarios("multi_turn.json")}


def test_end_to_end_scenarios_check_the_database_not_only_the_reply():
    for s in _scenarios("end_to_end.json"):
        expect = s["expect"]
        assert (
            "new_orders" in expect
            or "order_status" in expect
            or expect.get("no_confirmed_new_orders")
        ), s["id"]
        assert "stock" in expect, s["id"]
