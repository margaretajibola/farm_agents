# Task 2: Inventory agent

Covers commit `65960d5` on main. Written 2026-12-07.

## What this task added

The first working agent. A customer can ask "do you have tomatos?", "what's
in season in December?" or "what dairy do you sell?" and get an answer taken
from the database. It is made of two layers: three plain Python functions
that look things up (the tools), and an agent that lets a Claude model decide
which one to call. This agent only reads. It can never change anything.

The idea most worth understanding: **the model chooses which tool to call and
writes the reply, but every fact in the reply comes from the tool.**

If you have not read it yet, [Task 1](task-1-foundation.md) explains the
database and the read-only login this task relies on.

## Try it yourself

Run these from the `farm_agents` folder.

**1. Call a tool directly, with a typo.** No AI model is involved here.
Notice it found Tomatoes from "tomatos", and that `searched_for` keeps what
was typed.

```bash
.venv/bin/python -c "from farm.tools.inventory import check_stock; print(check_stock('tomatos'))"
```

```
{'name': 'Tomatoes', 'category': 'vegetables', 'unit': 'kg', 'price': 4.5, 'seasonal': True, 'season_months': [6, 7, 8, 9, 10], 'quantity': 40.0, 'in_stock': True, 'searched_for': 'tomatos'}
```

**2. Ask for something sold out.** Notice this is a normal answer with
`in_stock` false, not an error. The shop does sell strawberries; there are
just none today.

```bash
.venv/bin/python -c "from farm.tools.inventory import check_stock; print(check_stock('strawberries'))"
```

```
{'name': 'Strawberries', 'category': 'fruit', 'unit': 'punnet', 'price': 5.0, 'seasonal': True, 'season_months': [6, 7], 'quantity': 0.0, 'in_stock': False, 'searched_for': 'strawberries'}
```

**3. Ask for something ambiguous.** Notice the tool refuses to guess and
hands back the choices.

```bash
.venv/bin/python -c "from farm.tools.inventory import check_stock; print(check_stock('eggs'))"
```

```
{'error': "'eggs' could mean more than one product. Ask which one.", 'suggestions': ['Duck Eggs', 'Free-Range Eggs']}
```

**4. Ask for something the shop does not sell.**

```bash
.venv/bin/python -c "from farm.tools.inventory import check_stock; print(check_stock('dragonfruit'))"
```

```
{'error': "We don't sell anything called 'dragonfruit'."}
```

**5. Now the whole agent, with a real model.** This calls the Anthropic API
and costs a fraction of a cent.

```bash
.venv/bin/python - <<'EOF'
from langchain_anthropic import ChatAnthropic
from farm.agents.inventory import build_agent

agent = build_agent(ChatAnthropic(model="claude-haiku-5-5"))
result = agent.invoke({"messages": [{"role": "user", "content": "Do you have tomatos?"}]})
for message in result["messages"]:
    for call in getattr(message, "tool_calls", None) or []:
        print("TOOL CALL:", call["name"], call["args"])
print("REPLY:", result["messages"][-1].text)
EOF
```

When I ran it, the model called one tool and answered from its result:

```
TOOL CALL: check_stock {'product': 'tomatos'}
REPLY: Yes, we have tomatoes in stock. They're $4.50 per kg, and we have 40 kg available. Tomatoes are a seasonal item, in season June through October.
```

The wording will vary between runs. The price and quantity will not, because
they come from the database.

## The files

| File | What it is for |
| --- | --- |
| [farm/tools/inventory.py](../../farm/tools/inventory.py) | The three lookup functions: `check_stock`, `list_in_season`, `search_products`. |
| [farm/agents/inventory.py](../../farm/agents/inventory.py) | Wraps those functions as tools, holds the instructions for the model, and exposes `build_agent(model)`. |
| [tests/test_inventory.py](../../tests/test_inventory.py) | Tests for the tools, plus 10 questions put to a real model. |

## How it works

Follow "Do you have tomatos?" from start to finish.

```
Customer: "Do you have tomatos?"
      |
      v
Agent (Claude model + instructions)        farm/agents/inventory.py
      |  decides: this is one named product -> call check_stock("tomatos")
      v
check_stock("tomatos")                     farm/tools/inventory.py:79
      |  1. load every product and its stock (read-only login)
      |  2. exact name? no
      |  3. score each name against "tomatos" -> Tomatoes scores highest
      v
{"name": "Tomatoes", "price": 4.5, "quantity": 40.0, "in_stock": true, ...}
      |
      v
Agent writes the reply using only those values
```

### Step 1: loading the products

`_load_products()` ([farm/tools/inventory.py:46](../../farm/tools/inventory.py))
runs one query through `read_conn()` and adds an `in_stock` true/false to
each row. The shop has 25 products, so loading them all and matching in
Python is fine.

### Step 2: matching the name

`_score()` ([farm/tools/inventory.py:62](../../farm/tools/inventory.py))
gives each product name a score from 0 to 1 for how well it matches:

```python
def _score(query: str, name: str) -> float:
    name = _normalize(name)
    if query in name:
        return 1.0
    words = re.split(r"[\s-]+", name)
    return max(SequenceMatcher(None, query, part).ratio() for part in [name, *words])
```

- If what the customer typed appears inside the name, it scores 1.0. That is
  why "eggs" matches both "Duck Eggs" and "Free-Range Eggs".
- Otherwise it measures how similar the spelling is, against the whole name
  and against each word in it. "tomatos" against "tomatoes" scores well above
  the cutoff of 0.75.

### Step 3: deciding what to return

`check_stock()` ([farm/tools/inventory.py:79](../../farm/tools/inventory.py))
then has four possible outcomes:

| Situation | Returns |
| --- | --- |
| Exact name | That product |
| One clear best match | That product |
| Several about equally good | An error with `suggestions` |
| Nothing above the cutoff | An error saying the shop does not sell it |

### Step 4: the agent

The agent file is short. It wraps the three functions as tools and builds the
agent ([farm/agents/inventory.py:43](../../farm/agents/inventory.py)):

```python
def build_agent(model: BaseChatModel) -> Runnable:
    return create_agent(model, tools=TOOLS, system_prompt=SYSTEM_PROMPT, name="inventory")
```

`create_agent` comes from LangChain. It runs a loop: send the conversation to
the model, run any tool the model asks for, send the result back, and repeat
until the model answers in words. The model reads each function's docstring
to learn what the tool does, which is why the docstrings in the tools file
are written as instructions.

The system prompt ([farm/agents/inventory.py:20](../../farm/agents/inventory.py))
tells the model the rules, the main one being that every price, quantity and
season must come from a tool call.

## Decisions and why

- **Fuzzy matching is done in Python, not in the database.** Postgres has an
  extension for this, but turning it on is a schema change, and the project
  rule is that schema changes need a migration. With 25 products, Python's
  built-in `difflib` is simple and fast enough.
- **Ambiguous names return choices instead of a guess.** Answering about Duck
  Eggs when the customer meant Free-Range Eggs is worse than asking one more
  question.
- **Out of stock is an answer, not an error.** "We sell it but have none" and
  "we do not sell it" are different things to tell a customer.
- **Tools never raise errors to the model.** Each tool is wrapped by
  `_never_raise` ([farm/tools/inventory.py:33](../../farm/tools/inventory.py)),
  which turns any failure into `{"error": "..."}`. A crash would end the
  conversation; an error message lets the model apologise and carry on.
- **`build_agent(model)` takes the model as an argument.** The agent does not
  pick its own model. That is what lets you compare Haiku, Sonnet and Opus
  later without changing this file.
- **`list_in_season` leaves out year-round products.** "What's in season?"
  means what is special right now, not everything on the shelf.

## Words to know

- **Tool**: a function the model is allowed to ask for. The model cannot run
  code; it can only say "please call `check_stock` with `tomatos`", and the
  program runs it.
- **Agent**: a model, a set of tools and instructions, run in a loop until
  the model gives a final answer.
- **System prompt**: the standing instructions the model receives before the
  customer's message.
- **Docstring**: the description at the top of a Python function. Here it
  doubles as the tool's instructions to the model.
- **Fuzzy matching**: finding the closest name when the spelling is not
  exact.
- **Live test**: a test that calls the real model over the internet, as
  opposed to checking plain code.

## How it is tested

```bash
.venv/bin/python -m pytest tests/test_inventory.py -q
```

Result: 57 passed (47 without the model, 10 live).

What they protect:

- **Stock answers are right**: in stock, out of stock, unknown, ambiguous.
- **Typos and variations work**: "tomatos", "TOMATOES", "tomato", "chese",
  "sweetcorn".
- **Seasons are right**, and bad months such as 0 or 13 are rejected.
- **Prices come from the database.** A test changes a price and checks the
  tool returns the new one. This is the test that proves nothing is
  hardcoded.
- **The tools use the read-only login** and return an error instead of
  crashing when the database is down.
- **Ten real questions to a real model.** Each checks which tool was called
  and that the key fact is in the reply, for example 4.50 for tomatoes, and
  no invented price for dragonfruit.

Not tested: long conversations with follow-up questions. Each live test is a
single question.

The live tests skip themselves when `ANTHROPIC_API_KEY` is not set. To run
them against a different model, set `FARM_TEST_MODEL`.

## Still open

- **Live tests can occasionally fail on wording.** They passed on every run
  so far, but a real model may phrase an answer differently.
- **The 0.75 cutoff is a judgement call.** It is a constant at the top of the
  tools file if matching turns out too loose or too strict.
- **Inventory and orders match names differently.** Inventory accepts typos;
  the orders tools ([Task 4](task-4-orders.md)) insist on the exact name. The
  orchestrator in Task 5 needs to know that.
- **Plain `pytest` now calls the paid API** whenever the key is in `.env`.

## Check yourself

1. In the tomato example, where does the number 4.50 in the reply come from?
   How would you prove it?
2. What does the model actually do when it "uses a tool"?
3. Why does `check_stock("eggs")` return an error when the shop clearly sells
   eggs?
4. A customer asks about a product while the database is down. What does the
   tool return, and why is that better than an error being raised?
5. Why does `build_agent` take `model` as an argument?

### Answers

1. From the `products` table, by way of `check_stock`. Proof: change the
   price in the database and ask again. A test does exactly this.
2. It replies with a request naming a tool and its arguments. The program
   runs the function and sends the result back to the model, which then
   writes its answer.
3. Because two products match equally well, and guessing could give the
   customer the wrong price. The suggestions let the agent ask which one.
4. `{"error": "The inventory is not available right now..."}`. The model can
   pass that on politely, whereas a raised error would crash the
   conversation.
5. So the same agent can be run with any model. The choice of model is made
   by whoever builds the agent, which keeps the comparison of models a
   separate decision.
