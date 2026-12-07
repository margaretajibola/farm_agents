"""Task 2 tests: inventory tools and the inventory agent.

Tool tests run against the scratch database from conftest.py and the seed in
db/seed.py. Agent tests call the real model and are skipped when
ANTHROPIC_API_KEY is not set. FARM_TEST_MODEL picks the model.
"""

import json
import os
import re

import pytest

from farm.tools.inventory import check_stock, list_in_season, search_products

TEST_MODEL = os.environ.get("FARM_TEST_MODEL", "claude-haiku-5-5")


def names(result):
    return [p["name"] for p in result["products"]]


# --------------------------------------------------------------------------
# check_stock
# --------------------------------------------------------------------------


def test_check_stock_in_stock(test_db):
    result = check_stock("Tomatoes")
    assert result["name"] == "Tomatoes"
    assert result["in_stock"] is True
    assert result["quantity"] == 40
    assert result["unit"] == "kg"
    assert result["price"] == 4.5
    assert result["category"] == "vegetables"


def test_check_stock_out_of_stock_is_an_answer_not_an_error(test_db):
    result = check_stock("Sweet Corn")
    assert "error" not in result
    assert result["name"] == "Sweet Corn"
    assert result["in_stock"] is False
    assert result["quantity"] == 0


def test_check_stock_unknown_product(test_db):
    result = check_stock("Dragonfruit")
    assert set(result) == {"error"}
    assert "Dragonfruit" in result["error"]


@pytest.mark.parametrize("query", ["tomatos", "TOMATOES", "  tomatoes ", "tomato"])
def test_check_stock_fuzzy_and_case_insensitive(test_db, query):
    result = check_stock(query)
    assert result["name"] == "Tomatoes"
    assert result["searched_for"] == query


@pytest.mark.parametrize(
    "query, expected",
    [("honey", "Wildflower Honey"), ("cheese", "Cheddar Cheese"), ("sweetcorn", "Sweet Corn")],
)
def test_check_stock_partial_names(test_db, query, expected):
    assert check_stock(query)["name"] == expected


def test_check_stock_ambiguous_name_returns_suggestions(test_db):
    result = check_stock("eggs")
    assert "error" in result
    assert set(result["suggestions"]) == {"Free-Range Eggs", "Duck Eggs"}


@pytest.mark.parametrize("query", ["", "   "])
def test_check_stock_empty_name(test_db, query):
    assert "error" in check_stock(query)


# --------------------------------------------------------------------------
# list_in_season
# --------------------------------------------------------------------------


def test_list_in_season_july(test_db):
    result = list_in_season(7)
    assert result["month"] == 7
    assert result["month_name"] == "July"
    found = names(result)
    for name in ("Tomatoes", "Cucumbers", "Strawberries", "Blueberries", "Sweet Corn"):
        assert name in found
    # Year-round products are not "in season".
    assert "Carrots" not in found
    assert "Whole Milk" not in found


def test_list_in_season_flags_out_of_stock_items(test_db):
    by_name = {p["name"]: p for p in list_in_season(7)["products"]}
    assert by_name["Strawberries"]["in_stock"] is False
    assert by_name["Tomatoes"]["in_stock"] is True
    assert by_name["Tomatoes"]["price"] == 4.5


def test_list_in_season_december(test_db):
    found = names(list_in_season(12))
    assert found == ["Apple Cider"]


@pytest.mark.parametrize("month", [0, 13, -1, True])
def test_list_in_season_rejects_bad_months(test_db, month):
    assert "error" in list_in_season(month)


# --------------------------------------------------------------------------
# search_products
# --------------------------------------------------------------------------


def test_search_by_name(test_db):
    found = names(search_products("egg"))
    assert set(found) == {"Free-Range Eggs", "Duck Eggs"}


def test_search_within_category(test_db):
    found = names(search_products("apple", "fruit"))
    assert found == ["Apples"]
    assert "Apple Cider" in names(search_products("apple"))


def test_search_category_only_lists_the_category(test_db):
    result = search_products("", "dairy")
    assert set(names(result)) == {"Whole Milk", "Cheddar Cheese", "Butter", "Plain Yogurt"}
    assert all(p["category"] == "dairy" for p in result["products"])


def test_search_category_is_forgiving(test_db):
    assert set(names(search_products("", "Vegetable"))) == set(
        names(search_products("", "vegetables"))
    )


def test_search_fuzzy_name(test_db):
    assert "Cheddar Cheese" in names(search_products("chese"))


def test_search_unknown_category(test_db):
    result = search_products("milk", "toys")
    assert "error" in result
    assert "dairy" in result["error"]


def test_search_no_match_is_an_empty_list(test_db):
    result = search_products("dragonfruit")
    assert "error" not in result
    assert result["products"] == []


def test_search_includes_stock_and_price(test_db):
    (duck,) = search_products("duck eggs")["products"]
    assert duck["in_stock"] is False
    assert duck["quantity"] == 0
    assert duck["price"] == 5.5


# --------------------------------------------------------------------------
# Contract: JSON, prices from the database, never raise, read-only role
# --------------------------------------------------------------------------

CALLS = [
    (check_stock, ("Tomatoes",)),
    (check_stock, ("eggs",)),
    (check_stock, ("Dragonfruit",)),
    (list_in_season, (7,)),
    (list_in_season, (13,)),
    (search_products, ("egg", None)),
    (search_products, ("", "dairy")),
    (search_products, ("milk", "toys")),
]


@pytest.mark.parametrize("tool, args", CALLS)
def test_results_are_json_serializable(test_db, tool, args):
    result = tool(*args)
    assert isinstance(result, dict)
    json.dumps(result)


def test_prices_come_from_the_database(test_db, admin_conn):
    admin_conn.execute("UPDATE products SET price = 9.99 WHERE name = 'Tomatoes'")
    try:
        assert check_stock("Tomatoes")["price"] == 9.99
        assert search_products("tomatoes")["products"][0]["price"] == 9.99
    finally:
        admin_conn.execute("UPDATE products SET price = 4.50 WHERE name = 'Tomatoes'")


@pytest.mark.parametrize("tool, args", CALLS)
def test_database_failure_returns_an_error(monkeypatch, tool, args):
    monkeypatch.setenv(
        "DATABASE_URL_READONLY", "postgresql://nobody@127.0.0.1:1/none?connect_timeout=2"
    )
    result = tool(*args)
    assert set(result) == {"error"}


def test_tools_use_the_readonly_role(test_db, monkeypatch):
    import farm.tools.inventory as inventory

    used = []
    real = inventory.read_conn

    def spy():
        used.append("read_conn")
        return real()

    monkeypatch.setattr(inventory, "read_conn", spy)
    monkeypatch.delenv("DATABASE_URL_ORDERS", raising=False)
    check_stock("Tomatoes")
    list_in_season(7)
    search_products("egg")
    assert used == ["read_conn"] * 3


# --------------------------------------------------------------------------
# Agent
# --------------------------------------------------------------------------


def test_build_agent_returns_a_runnable_with_the_three_tools():
    from langchain_anthropic import ChatAnthropic
    from langchain_core.runnables import Runnable

    from farm.agents.inventory import TOOLS, build_agent

    model = ChatAnthropic(model=TEST_MODEL, api_key="not-used")
    agent = build_agent(model)
    assert isinstance(agent, Runnable)
    assert sorted(t.name for t in TOOLS) == ["check_stock", "list_in_season", "search_products"]


# question, tools any of which may answer it, patterns the reply must match,
# patterns the reply must not match
SAMPLES = [
    ("Do you have tomatos, and how much are they?", {"check_stock", "search_products"}, [r"4\.50?\b"], []),
    ("Are strawberries in stock?", {"check_stock", "search_products"}, [r"out of stock|not in stock|sold out|don.t have|do not have|unavailable|not available"], []),
    ("How many dozen free-range eggs do you have?", {"check_stock", "search_products"}, [r"\b36\b"], []),
    ("Which fruit is in season in October?", {"list_in_season"}, [r"apple", r"pear"], []),
    ("What's in season in December?", {"list_in_season"}, [r"cider"], [r"tomato"]),
    ("What dairy products do you sell?", {"search_products"}, [r"milk", r"cheddar", r"butter", r"yogh?urt"], []),
    ("How much is a jar of honey?", {"check_stock", "search_products"}, [r"(?<![\d.])9(\.00)?(?![\d.])"], []),
    ("Can I buy duck eggs today?", {"check_stock", "search_products"}, [r"out of stock|not in stock|sold out|don.t have|do not have|unavailable|not available"], []),
    ("Do you have dragonfruit?", {"check_stock", "search_products"}, [r"\bno\b|n.t|not"], [r"\d+\.\d\d"]),
    ("Do you have eggs?", {"check_stock", "search_products"}, [r"free.range", r"duck"], []),
]


@pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY is not set")
@pytest.mark.parametrize("question, tools, must, must_not", SAMPLES, ids=[s[0] for s in SAMPLES])
def test_agent_answers_sample_questions(test_db, question, tools, must, must_not):
    from langchain_anthropic import ChatAnthropic

    from farm.agents.inventory import build_agent

    agent = build_agent(ChatAnthropic(model=TEST_MODEL))
    messages = agent.invoke({"messages": [{"role": "user", "content": question}]})["messages"]

    called = {c["name"] for m in messages for c in getattr(m, "tool_calls", None) or []}
    assert called & tools, f"expected one of {tools}, got {called}"

    reply = messages[-1].text.lower()
    for pattern in must:
        assert re.search(pattern, reply), f"{pattern!r} not in reply: {reply}"
    for pattern in must_not:
        assert not re.search(pattern, reply), f"{pattern!r} in reply: {reply}"
