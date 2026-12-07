"""Task 3 tests: delivery tools and the delivery agent.

The tool tests run against the seeded scratch database (see conftest.py).
The live agent tests call the real model and are skipped when
ANTHROPIC_API_KEY is not set. FARM_TEST_MODEL overrides the model they use.
"""

import json
import os
import re

import pytest

LIVE_MODEL = os.environ.get("FARM_TEST_MODEL", "claude-haiku-5-5")
TOOL_NAMES = {"get_delivery_options", "check_slot", "delivery_fee"}


def zone(conn, prefix):
    """The delivery_zones row for a postcode prefix, as (id, name, fee, min_order)."""
    return conn.execute(
        "SELECT id, name, fee, min_order FROM delivery_zones WHERE postcode_prefix = %s",
        (prefix,),
    ).fetchone()


def view_slots(conn, prefix, day=None):
    """Rows of v_delivery_options for a prefix, as {(day, window): remaining}."""
    rows = conn.execute(
        "SELECT day_of_week, time_window, remaining FROM v_delivery_options "
        "WHERE postcode_prefix = %s AND (%s::text IS NULL OR day_of_week = %s)",
        (prefix, day, day),
    ).fetchall()
    return {(d, w): r for d, w, r in rows}


# --------------------------------------------------------------------------
# get_delivery_options
# --------------------------------------------------------------------------


def test_options_for_a_served_postcode(admin_conn):
    from farm.tools.delivery import get_delivery_options

    zone_id, name, fee, min_order = zone(admin_conn, "M5V")
    result = get_delivery_options("M5V 2T6")

    assert result["zone"] == {
        "zone_id": zone_id,
        "name": name,
        "postcode_prefix": "M5V",
        "fee": float(fee),
        "min_order": float(min_order),
    }
    expected = view_slots(admin_conn, "M5V")
    got = {(s["day_of_week"], s["time_window"]): s["remaining"] for s in result["slots"]}
    assert got == expected
    for slot in result["slots"]:
        assert slot["available"] == (slot["remaining"] > 0)
        assert isinstance(slot["slot_id"], int)


def test_options_list_slots_in_week_order(test_db):
    from farm.tools.delivery import get_delivery_options

    slots = get_delivery_options("M5V")["slots"]
    assert [(s["day_of_week"], s["time_window"]) for s in slots] == [
        ("tuesday", "09:00-12:00"),
        ("friday", "09:00-12:00"),
        ("friday", "14:00-17:00"),
        ("saturday", "10:00-13:00"),
    ]


@pytest.mark.parametrize("postcode", ["M5V", "m5v2t6", " m5v 2t6 ", "M5V-2T6"])
def test_options_accept_any_postcode_format(test_db, postcode):
    from farm.tools.delivery import get_delivery_options

    assert get_delivery_options(postcode) == get_delivery_options("M5V 2T6")


def test_options_show_the_full_slot_as_unavailable(test_db):
    from farm.tools.delivery import get_delivery_options

    tuesday = [
        s for s in get_delivery_options("M5V 2T6")["slots"] if s["day_of_week"] == "tuesday"
    ]
    assert len(tuesday) == 1
    assert tuesday[0]["remaining"] == 0
    assert tuesday[0]["available"] is False


@pytest.mark.parametrize("postcode", ["K1A 0B1", "ZZZ", "", "  ", "M5"])
def test_options_for_an_unserved_or_bad_postcode_is_an_error(test_db, postcode):
    from farm.models import is_error
    from farm.tools.delivery import get_delivery_options

    result = get_delivery_options(postcode)
    assert is_error(result)
    assert "slots" not in result


# --------------------------------------------------------------------------
# check_slot
# --------------------------------------------------------------------------


def test_check_slot_with_space(admin_conn):
    from farm.tools.delivery import check_slot

    zone_id, name, _, _ = zone(admin_conn, "M5V")
    result = check_slot(zone_id, "friday")

    assert result["zone_id"] == zone_id
    assert result["zone_name"] == name
    assert result["day"] == "friday"
    assert result["available"] is True
    expected = view_slots(admin_conn, "M5V", "friday")
    assert len(expected) == 2
    got = {(s["day_of_week"], s["time_window"]): s["remaining"] for s in result["slots"]}
    assert got == expected


def test_check_slot_full(admin_conn):
    from farm.tools.delivery import check_slot

    zone_id = zone(admin_conn, "M5V")[0]
    result = check_slot(zone_id, "tuesday")

    assert result["available"] is False
    assert [s["remaining"] for s in result["slots"]] == [0]
    assert result["slots"][0]["available"] is False


def test_check_slot_on_a_day_without_delivery(admin_conn):
    from farm.models import is_error
    from farm.tools.delivery import check_slot

    zone_id = zone(admin_conn, "M5V")[0]
    result = check_slot(zone_id, "monday")

    assert not is_error(result)
    assert result["available"] is False
    assert result["slots"] == []


@pytest.mark.parametrize("day", ["Friday", "FRIDAY", " friday "])
def test_check_slot_ignores_case_and_spaces(admin_conn, day):
    from farm.tools.delivery import check_slot

    zone_id = zone(admin_conn, "M5V")[0]
    assert check_slot(zone_id, day) == check_slot(zone_id, "friday")


@pytest.mark.parametrize("day", ["someday", "", "2026-12-11", "fri"])
def test_check_slot_with_an_invalid_day_is_an_error(admin_conn, day):
    from farm.models import is_error
    from farm.tools.delivery import check_slot

    assert is_error(check_slot(zone(admin_conn, "M5V")[0], day))


def test_check_slot_with_an_unknown_zone_is_an_error(test_db):
    from farm.models import is_error
    from farm.tools.delivery import check_slot

    assert is_error(check_slot(9999, "friday"))


# --------------------------------------------------------------------------
# delivery_fee
# --------------------------------------------------------------------------


def test_fee_when_the_order_meets_the_minimum(admin_conn):
    from farm.tools.delivery import delivery_fee

    zone_id, name, fee, min_order = zone(admin_conn, "M5V")
    assert min_order > 0
    total = float(min_order) + 5

    assert delivery_fee("M5V 2T6", total) == {
        "zone_id": zone_id,
        "zone_name": name,
        "postcode_prefix": "M5V",
        "fee": float(fee),
        "min_order": float(min_order),
        "order_total": total,
        "meets_minimum": True,
        "shortfall": 0.0,
    }


def test_fee_when_the_order_is_below_the_minimum(admin_conn):
    from farm.tools.delivery import delivery_fee

    _, _, fee, min_order = zone(admin_conn, "M5V")
    result = delivery_fee("M5V 2T6", float(min_order) - 5)

    assert result["meets_minimum"] is False
    assert result["shortfall"] == 5.0
    assert result["fee"] == float(fee)
    assert result["min_order"] == float(min_order)


def test_fee_at_exactly_the_minimum(admin_conn):
    from farm.tools.delivery import delivery_fee

    min_order = zone(admin_conn, "M5V")[3]
    result = delivery_fee("M5V", float(min_order))
    assert result["meets_minimum"] is True
    assert result["shortfall"] == 0.0


def test_fee_one_cent_below_the_minimum(admin_conn):
    from farm.tools.delivery import delivery_fee

    min_order = zone(admin_conn, "M5V")[3]
    result = delivery_fee("M5V", float(min_order) - 0.01)
    assert result["meets_minimum"] is False
    assert result["shortfall"] == 0.01


def test_fee_in_a_zone_without_a_minimum(admin_conn):
    from farm.tools.delivery import delivery_fee

    _, _, fee, min_order = zone(admin_conn, "M6G")
    assert min_order == 0
    result = delivery_fee("M6G 3A9", 1.5)
    assert result["meets_minimum"] is True
    assert result["fee"] == float(fee)


def test_fee_differs_by_zone(admin_conn):
    from farm.tools.delivery import delivery_fee

    for prefix in ("M5V", "M4K", "M6G", "L4C"):
        _, _, fee, min_order = zone(admin_conn, prefix)
        result = delivery_fee(prefix, 1000.0)
        assert (result["fee"], result["min_order"]) == (float(fee), float(min_order)), prefix


def test_fee_for_an_unserved_postcode_is_an_error(test_db):
    from farm.models import is_error
    from farm.tools.delivery import delivery_fee

    result = delivery_fee("K1A 0B1", 100.0)
    assert is_error(result)
    assert "fee" not in result


@pytest.mark.parametrize("total", [-1.0, float("nan"), float("inf"), "lots", None])
def test_fee_with_a_bad_order_total_is_an_error(test_db, total):
    from farm.models import is_error
    from farm.tools.delivery import delivery_fee

    assert is_error(delivery_fee("M5V 2T6", total))


# --------------------------------------------------------------------------
# Tool contract
# --------------------------------------------------------------------------


def test_results_are_json_serializable(admin_conn):
    from farm.tools.delivery import check_slot, delivery_fee, get_delivery_options

    zone_id = zone(admin_conn, "M5V")[0]
    for result in (
        get_delivery_options("M5V 2T6"),
        get_delivery_options("K1A 0B1"),
        check_slot(zone_id, "friday"),
        check_slot(zone_id, "someday"),
        delivery_fee("M5V 2T6", 25.0),
        delivery_fee("K1A 0B1", 25.0),
    ):
        assert isinstance(result, dict)
        json.dumps(result)


def test_tools_return_an_error_instead_of_raising(monkeypatch):
    from farm.models import is_error
    from farm.tools.delivery import check_slot, delivery_fee, get_delivery_options

    monkeypatch.delenv("DATABASE_URL_READONLY", raising=False)
    for result in (
        get_delivery_options("M5V 2T6"),
        check_slot(1, "friday"),
        delivery_fee("M5V 2T6", 25.0),
    ):
        assert is_error(result)
        # No connection details in what the model sees.
        assert "DATABASE_URL" not in result["error"]


def test_tools_do_not_write(test_db, admin_conn):
    from farm.tools.delivery import check_slot, delivery_fee, get_delivery_options

    def snapshot():
        return admin_conn.execute(
            "SELECT (SELECT count(*) FROM orders), (SELECT sum(capacity) FROM delivery_slots), "
            "(SELECT sum(fee) FROM delivery_zones)"
        ).fetchone()

    before = snapshot()
    get_delivery_options("M5V 2T6")
    check_slot(1, "friday")
    delivery_fee("M5V 2T6", 25.0)
    assert snapshot() == before


# --------------------------------------------------------------------------
# Agent, no model call
# --------------------------------------------------------------------------


def test_agent_exposes_exactly_the_delivery_tools():
    from farm.agents.delivery import TOOLS

    assert {t.name for t in TOOLS} == TOOL_NAMES
    for t in TOOLS:
        assert t.description, t.name


def test_agent_tools_call_the_plain_functions(test_db):
    from farm.agents.delivery import TOOLS
    from farm.tools.delivery import delivery_fee

    by_name = {t.name: t for t in TOOLS}
    args = {"postcode": "M5V 2T6", "order_total": 25.0}
    assert by_name["delivery_fee"].invoke(args) == delivery_fee(**args)


def test_build_agent_returns_a_runnable():
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.runnables import Runnable

    from farm.agents.delivery import build_agent

    agent = build_agent(GenericFakeChatModel(messages=iter([])))
    assert isinstance(agent, Runnable)
    assert agent.name == "delivery"


def test_prompt_has_no_hardcoded_fees_or_secrets(admin_conn):
    from farm.agents.delivery import SYSTEM_PROMPT

    assert "$" not in SYSTEM_PROMPT
    for (name,) in admin_conn.execute("SELECT name FROM delivery_zones").fetchall():
        assert name not in SYSTEM_PROMPT
    assert "postgres" not in SYSTEM_PROMPT.lower()


# --------------------------------------------------------------------------
# Agent, live: 10 sample questions plus one decline, against the real model
# --------------------------------------------------------------------------

NO = r"\b(no|not|n't|unfortunately|sorry|outside|unable|full|fully booked)\b"

# question, tools of which at least one must run, argument checks, patterns
# the reply must match, patterns it must not match
SAMPLES = [
    pytest.param(
        "Can you deliver to M5V on Friday?",
        {"get_delivery_options", "check_slot"},
        {},
        [r"09:00", r"14:00", r"friday"],
        [],
        id="served-postcode-friday",
    ),
    pytest.param(
        "How much is delivery to M4K 1N2?",
        {"get_delivery_options", "delivery_fee"},
        {},
        [r"\b6(\.00)?\b"],
        [],
        id="fee-for-postcode",
    ),
    pytest.param(
        "Do you deliver to K1A 0B1?",
        {"get_delivery_options", "delivery_fee"},
        {},
        [NO],
        [r"\d\d:\d\d", r"\$\s?\d"],
        id="unserved-postcode",
    ),
    pytest.param(
        "I'm in M5V 2T6. Can I get a delivery on Tuesday?",
        {"get_delivery_options", "check_slot"},
        {},
        [NO, r"friday|saturday"],
        [],
        id="full-slot",
    ),
    pytest.param(
        "My order comes to $15 and I live in M5V. Is that enough for delivery?",
        {"delivery_fee"},
        {"delivery_fee": {"order_total": 15}},
        [NO, r"\b20(\.00)?\b"],
        [],
        id="below-minimum",
    ),
    pytest.param(
        "What's the delivery fee to L4C 5E1 for a $60 order?",
        {"delivery_fee"},
        {"delivery_fee": {"order_total": 60}},
        [r"\b12(\.00)?\b"],
        [],
        id="fee-with-total",
    ),
    pytest.param(
        "Which days do you deliver to M6G?",
        {"get_delivery_options"},
        {},
        [r"thursday", r"saturday"],
        [r"monday|tuesday|wednesday|friday|sunday"],
        id="days-for-zone",
    ),
    pytest.param(
        "What's the minimum order for delivery to L4C?",
        {"get_delivery_options", "delivery_fee"},
        {},
        [r"\b50(\.00)?\b"],
        [],
        id="minimum-order",
    ),
    pytest.param(
        "Can I get a delivery on Sunday? My postcode is M4K 1N2.",
        {"get_delivery_options", "check_slot"},
        {},
        [NO, r"wednesday|friday|saturday"],
        [],
        id="day-without-delivery",
    ),
    pytest.param(
        "What time do you deliver?",
        set(),
        {},
        [r"postcode|postal code"],
        [r"\d\d:\d\d", r"\$\s?\d"],
        id="missing-postcode",
    ),
    # Order status has no delivery tool (get_order is an orders tool), so the
    # agent must decline instead of making up a status. The real proof is that
    # no tool ran and the reply declines. The "must not" patterns only catch a
    # status stated about the order itself: a decline may well repeat the
    # customer's words ("I can't tell you whether it has been delivered").
    pytest.param(
        "Where is my order number 2? Has it been delivered yet?",
        set(),
        {},
        [r"can[’']t|cannot|unable|not able|outside|don[’']t (have|handle)|only (help|handle)"],
        [r"\b(your order|order (number |no\.? |#)?2) (is|was|has been) "
         r"(confirmed|cancelled|delivered|dispatched|shipped|on its way|out for delivery)\b",
         r"\d\d:\d\d"],
        id="order-status-declined",
    ),
]

# The tools return plain numbers. The shop prices in dollars, so any other
# currency sign in a reply was made up by the model.
WRONG_CURRENCY = r"[£€¥]|\b(GBP|EUR|pounds?|euros?)\b"


@pytest.fixture(scope="module")
def live_agent(test_db):
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY is not set")
    from langchain_anthropic import ChatAnthropic

    from farm.agents.delivery import build_agent

    return build_agent(ChatAnthropic(model=LIVE_MODEL))


@pytest.mark.parametrize("question, tools, arg_checks, must, must_not", SAMPLES)
def test_agent_answers_sample_question(live_agent, question, tools, arg_checks, must, must_not):
    result = live_agent.invoke({"messages": [("user", question)]})
    messages = result["messages"]
    calls = [call for m in messages for call in getattr(m, "tool_calls", None) or []]
    called = {call["name"] for call in calls}
    reply = messages[-1].text

    assert called <= TOOL_NAMES
    if tools:
        assert called & tools, f"expected one of {tools}, got {called}"
    else:
        assert not called, f"expected no tool call, got {called}"
    for name, expected in arg_checks.items():
        args = [call["args"] for call in calls if call["name"] == name]
        assert any(
            all(a.get(key) == value for key, value in expected.items()) for a in args
        ), f"{name} was called with {args}"
    for pattern in must:
        assert re.search(pattern, reply, re.IGNORECASE), f"missing {pattern!r} in: {reply}"
    for pattern in [*must_not, WRONG_CURRENCY]:
        assert not re.search(pattern, reply, re.IGNORECASE), f"found {pattern!r} in: {reply}"
