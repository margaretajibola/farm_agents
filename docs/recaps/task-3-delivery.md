# Task 3: Delivery agent

Covers commit `0d73267` on main. Written 2026-12-07.

## What this task added

The second agent. A customer can ask "can you deliver to M5V on Friday?" or
"what does delivery cost?" and get an answer from the database: which zone
their postcode is in, which days and time windows are open, the fee, and the
minimum order. Like the inventory agent, it only reads.

It is built the same way as the inventory agent: three lookup functions and a
thin agent around them. If you understood [Task 2](task-2-inventory.md), the
structure here will be familiar. What is new is the delivery logic: postcodes,
weekly slots, and slots that fill up.

## Try it yourself

Run these from the `farm_agents` folder.

**1. Look up a postcode, typed messily.** Notice "m5v 2t6" is understood, and
that the Tuesday slot comes back with `available` false.

```bash
.venv/bin/python -c "
from farm.tools.delivery import get_delivery_options
r = get_delivery_options('m5v 2t6')
print(r['zone'])
for slot in r['slots']: print(slot)"
```

```
{'zone_id': 1, 'name': 'Downtown West', 'postcode_prefix': 'M5V', 'fee': 5.0, 'min_order': 20.0}
{'slot_id': 1, 'day_of_week': 'tuesday', 'time_window': '09:00-12:00', 'capacity': 2, 'remaining': 0, 'available': False}
{'slot_id': 2, 'day_of_week': 'friday', 'time_window': '09:00-12:00', 'capacity': 8, 'remaining': 8, 'available': True}
{'slot_id': 3, 'day_of_week': 'friday', 'time_window': '14:00-17:00', 'capacity': 8, 'remaining': 8, 'available': True}
{'slot_id': 4, 'day_of_week': 'saturday', 'time_window': '10:00-13:00', 'capacity': 10, 'remaining': 10, 'available': True}
```

**2. Check the fee for a small order.** Notice `meets_minimum` is false and
`shortfall` says how much more the customer needs to spend.

```bash
.venv/bin/python -c "from farm.tools.delivery import delivery_fee; print(delivery_fee('M5V', 12.5))"
```

```
{'zone_id': 1, 'zone_name': 'Downtown West', 'postcode_prefix': 'M5V', 'fee': 5.0, 'min_order': 20.0, 'order_total': 12.5, 'meets_minimum': False, 'shortfall': 7.5}
```

**3. Try a postcode the farm does not serve.**

```bash
.venv/bin/python -c "from farm.tools.delivery import get_delivery_options; print(get_delivery_options('K1A 0B1'))"
```

```
{'error': 'We do not deliver to postcodes starting with K1A.'}
```

**4. Now the whole agent, with a real model, asking for the full slot.** This
calls the Anthropic API.

```bash
.venv/bin/python - <<'EOF'
from langchain_anthropic import ChatAnthropic
from farm.agents.delivery import build_agent

agent = build_agent(ChatAnthropic(model="claude-haiku-5-5"))
result = agent.invoke({"messages": [{"role": "user", "content": "Can you deliver to M5V on Tuesday?"}]})
for message in result["messages"]:
    for call in getattr(message, "tool_calls", None) or []:
        print("TOOL CALL:", call["name"], call["args"])
print("REPLY:", result["messages"][-1].text)
EOF
```

When I ran it:

```
TOOL CALL: get_delivery_options {'postcode': 'M5V'}
REPLY: Sorry, Tuesday delivery to M5V is fully booked. The Tuesday 09:00-12:00 window has no places left.

These windows are still available for M5V:
- Friday, 09:00-12:00
- Friday, 14:00-17:00
- Saturday, 10:00-13:00

Delivery to this area is $5.00, with a minimum order of $20.00.
```

Notice it did not promise the full slot, and it offered the open ones. Both
behaviours come from the instructions in the agent file.

## The files

| File | What it is for |
| --- | --- |
| [farm/tools/delivery.py](../../farm/tools/delivery.py) | The three lookup functions: `get_delivery_options`, `check_slot`, `delivery_fee`. |
| [farm/agents/delivery.py](../../farm/agents/delivery.py) | Wraps them as tools, holds the model's instructions, exposes `build_agent(model)`. |
| [tests/test_delivery.py](../../tests/test_delivery.py) | Tests for the tools, plus 11 questions put to a real model. |

## How it works

Follow "Can you deliver to M5V on Tuesday?".

### Step 1: postcode to zone

The farm delivers by zone, and a zone is identified by the first three
characters of the postcode. `_prefix()`
([farm/tools/delivery.py:28](../../farm/tools/delivery.py)) cleans up
whatever the customer typed:

```python
def _prefix(postcode: str) -> str | None:
    if not isinstance(postcode, str):
        return None
    cleaned = "".join(ch for ch in postcode if ch.isalnum()).upper()
    return cleaned[:PREFIX_LENGTH] if len(cleaned) >= PREFIX_LENGTH else None
```

So `m5v 2t6`, `M5V2T6` and `M5V` all become `M5V`.
`_zone_for_postcode()` ([farm/tools/delivery.py:36](../../farm/tools/delivery.py))
then looks that prefix up in `delivery_zones`. No match means the farm does
not deliver there.

### Step 2: zone to slots

`get_delivery_options()` ([farm/tools/delivery.py:61](../../farm/tools/delivery.py))
reads the zone's slots from the `v_delivery_options` view. The view was built
in [Task 1](task-1-foundation.md) and already knows how many places are left
in each slot. `_slots()` ([farm/tools/delivery.py:53](../../farm/tools/delivery.py))
sorts them Monday to Sunday and adds `available`, which is true when
`remaining` is above zero.

### Step 3: the reply

The model sees that Tuesday has `available` false and the other three slots
are open, and writes the reply you saw above.

### The other two tools

- `check_slot(zone_id, day)` ([farm/tools/delivery.py:80](../../farm/tools/delivery.py))
  answers "is there space on Friday?" for a zone. A day with no delivery at
  all returns `available` false with an empty list, not an error, because "we
  do not deliver on Mondays" is a real answer.
- `delivery_fee(postcode, order_total)` ([farm/tools/delivery.py:117](../../farm/tools/delivery.py))
  returns the fee and compares the order total with the zone's minimum.

## Decisions and why

- **A full slot is still listed.** The tool could have hidden full slots.
  Showing them with `available` false lets the agent say "Tuesday is full,
  but Friday is open" instead of pretending Tuesday does not exist.
- **Days are days of the week, not dates.** Slots repeat every week, so
  "Friday" means any Friday. This keeps version 1 simple, and it means the
  assistant cannot yet say "Friday the 11th".
- **Money is calculated with `Decimal`, not ordinary floats.** Ordinary
  floating-point numbers make small errors with money (0.1 + 0.2 is not
  exactly 0.3). `delivery_fee` converts the total to `Decimal` before
  comparing it with the minimum, then converts back for the model.
- **Errors hide technical details.** If the database is unreachable, the
  customer sees "Delivery information is unavailable right now", not a
  connection string. Leaking those details is both unhelpful and a security
  risk.
- **The agent declines order questions.** SPEC.md lists "order status" under
  the Delivery agent, but there is no delivery tool that can look up an
  order. The agent is told to say it cannot help with orders, so it does not
  make a status up.
- **The agent asks for a postcode before calling a tool.** Nothing about
  delivery can be answered without one.
- **The prompt was tightened after the live tests turned out flaky.** Running
  the same questions many times showed three real problems, each fixed with
  one instruction in
  [farm/agents/delivery.py](../../farm/agents/delivery.py):
  - Given only `L4C`, the agent sometimes asked for the "full postcode". The
    tools only need the first three characters, so it is now told a prefix is
    enough.
  - The tools return plain numbers, and the model added a currency sign of
    its own, sometimes a pound sign. It is now told amounts are in dollars. A
    test checks every live reply for a wrong currency.
  - It sometimes guessed a `zone_id` before looking one up, then told the
    customer about the failed lookup. It is now told to look the postcode up
    first and not to narrate its tool calls.
- **No amounts appear in the prompt, even as examples.** A test forbids a
  dollar sign in the instructions, so a fee can never be copied into them and
  go stale. That is why the currency rule is written in words.

## Words to know

Most terms are covered in the [Task 2 recap](task-2-inventory.md#words-to-know).
New here:

- **Zone**: an area the farm delivers to, identified by a postcode prefix,
  with its own fee and minimum order.
- **Slot**: one delivery time window on one day of the week, in one zone,
  with a limit on how many orders it can take.
- **Capacity, booked, remaining**: how many orders a slot can take, how many
  confirmed orders it has, and the difference.
- **Decimal**: a number type that stores money exactly.

## How it is tested

```bash
.venv/bin/python -m pytest tests/test_delivery.py -q
```

Result: 53 passed (42 without the model, 11 live). The live tests passed on
six full runs in a row after the fixes described under "Decisions and why".

What they protect:

- **Postcodes**: served, unserved, messy formats, and too short to use.
- **Slots**: the full Tuesday slot is reported as full; a day with no
  delivery is handled; an invalid day name or unknown zone is an error.
- **Fees and minimums**: read from the database, with the shortfall worked
  out correctly, and negative or non-numeric totals rejected.
- **The tools never raise**, even with no database available.
- **Eleven real questions to a real model**, each checked in code for the
  right tool and for the fee, day or window from the database. One of them
  checks that the agent declines "where is my order?".

Not tested: nothing checks that a slot's remaining places go down when an
order is confirmed through the orders agent, because no tool attaches a slot
to an order yet (see below).

## Still open

- **No tool attaches a delivery slot to an order.** The `orders` table has a
  `delivery_slot_id` column, but nothing sets it. So "order tomatoes and
  deliver Friday" can be quoted and checked, but the chosen slot is not
  recorded. This needs a spec decision before Task 5.
- **Who answers "where is my order?"** The spec gives it to Delivery, the
  only tool for it belongs to Orders. Also a decision for Task 5.
- **Live test checks are written against the seed values.** If fees or slots
  in `db/seed.py` change, those expected values need updating.
- **Live tests can still fail now and then.** They call a real model, and a
  model can word a reply in a way a pattern does not expect. One such failure
  appeared once in ten runs before the last fix and could not be reproduced.

## Check yourself

1. A customer types "m5v2t6". How does the tool know which zone that is?
2. Why does the tool return the full Tuesday slot instead of leaving it out?
3. Two customers have draft orders for the M5V Tuesday slot. Does that change
   `remaining`? Where is that decided?
4. Why does `delivery_fee` use `Decimal`?
5. A customer asks the delivery agent "has order 2 been delivered?". What
   happens, and why is that the right behaviour for now?

### Answers

1. `_prefix()` strips everything except letters and digits, upper-cases it and
   keeps the first three characters, giving `M5V`. That prefix is looked up
   in `delivery_zones`.
2. So the agent can tell the customer it is full and offer alternatives. If
   it were hidden, the agent could only say there is no Tuesday delivery,
   which is not true.
3. No. The `v_delivery_options` view from Task 1 counts only confirmed
   orders. The delivery tools do not decide this; they read what the view
   says.
4. Because ordinary floats cannot store many money amounts exactly, and a
   comparison such as "does 19.999999 meet a 20.00 minimum" could go wrong.
5. It says it cannot help with orders. It has no tool that reads orders, so
   any status it gave would be invented.
