# Task 5: Orchestrator

Covers commit `b6203b4` on branch `task/orchestrator` (not merged to main yet). Written 2026-12-09.

## What this task added

Until now there were three separate specialists, each tested alone. This task joins them into one assistant. A customer sends one message, and the system decides who should answer, runs those specialists in order, and returns one reply. It remembers the conversation, and it is reachable over HTTP at `/chat`.

For a customer this means they can now say "Order 2 kg of tomatoes and deliver them Friday" in one sentence, see one summary, and say yes once.

Two things were added to Orders along the way: a tool that saves a delivery slot on an order, and a second check of that slot at the moment of confirming.

## Try it yourself

Run these from the `farm_agents` folder. The local database must be running (`pg_isready -h 127.0.0.1 -p 54329`).

**1. The offline tests for this task.**

```bash
ANTHROPIC_API_KEY= .venv/bin/python -m pytest tests/test_routing.py -q
```

```
..........................................sssss                          [100%]
42 passed, 5 skipped in 4.47s
```

Notice the five `s`. Those are the tests that call a real model. Setting the key to empty skips them, so this run costs nothing.

**2. Start the assistant.** Use `python -m uvicorn`, not the `uvicorn` command: the space in the `software_learning ` folder name breaks the short form.

```bash
.venv/bin/python -m uvicorn farm.api:app --port 8011
```

**3. In a second terminal, ask a question.**

```bash
curl -s localhost:8011/chat -H 'content-type: application/json' -d '{"conversation_id": "demo", "customer_id": 1, "message": "Do you have tomatoes?"}'
```

```
{"conversation_id":"demo","reply":"Yes, we have tomatoes in stock. There are 40 kg available at $4.50 per kg. They're a seasonal product, in season June through October.","awaiting_confirmation":false,"behavior":"answer","agents":["inventory"]}
```

Notice `"agents":["inventory"]`. The reply tells you who answered.

**4. Order with delivery, in the same conversation.**

```bash
curl -s localhost:8011/chat -H 'content-type: application/json' -d '{"conversation_id": "demo", "customer_id": 1, "message": "Order 2 kg of them and 2 jars of wildflower honey, delivered Friday morning."}'
```

The reply text was:

```
Order 5: 2 x Tomatoes (kg) at $4.50 = $9.00; 2 x Wildflower Honey (jar) at $9.00 = $18.00. Total $27.00. Delivery: Friday 09:00-12:00 to Downtown West, fee $5.00 on top of the total. Reply yes to confirm this order, or no to leave it as a draft.
```

with `"awaiting_confirmation":true` and `"agents":["orders","delivery"]`. Notice three things. "Them" became Tomatoes. The customer never gave a postcode: it came from their record. And this text was written by code from the database, not by a model.

**5. Say yes.**

```bash
curl -s localhost:8011/chat -H 'content-type: application/json' -d '{"conversation_id": "demo", "customer_id": 1, "message": "yes"}'
```

The reply began `Your order is confirmed. Order 5:` and `agents` was `["orders","delivery","orders"]`. Orders ran twice. "How it works" explains why.

When you finish, stop the server with Ctrl+C and reset the data with `.venv/bin/python -m db.seed`.

## The files

| File | What it is for |
| --- | --- |
| `farm/agents/orchestrator.py` | The routing decision and the step that merges two answers. No tools, no database. |
| `farm/graph.py` | Wires router, specialists and merge step into one flow, keeps memory, and handles the pause for a yes. |
| `farm/api.py` | The web address `/chat` that a browser or app talks to. |
| `farm/tools/orders.py` | New tool `set_delivery_slot`. `confirm_order` now re-checks the slot. An order now shows its delivery details. |
| `farm/agents/orders.py` | The Orders agent gets the new tool, asks for confirmation once, and writes amounts as `$x.xx`. |
| `tests/test_routing.py` | 42 offline tests and 5 live tests for everything above. |
| `tests/test_orders.py` | 19 new tests for the delivery slot. |
| `CLAUDE.md` | Three decisions recorded under 2026-12-09. |

## How it works

Follow the order from step 4 above.

```
customer message
      |
   [route] ----- refuse / clarify -----> [reply] --> done
      |
      v
 [specialist] <---+
      |           |  more steps left
    [plan] -------+
      |
  [combine] --> done
```

**1. `chat()` receives the message** ([farm/graph.py:295](../../farm/graph.py#L295)). It reads the customer's name and postcode from the database with the read-only role (`load_customer`, line 88). It then checks whether this conversation is paused waiting for a yes. It is not, so the message goes into the graph.

**2. `route` asks the model who should handle it** ([farm/graph.py:210](../../farm/graph.py#L210)). The model must answer in a fixed shape, the `Route` class ([farm/agents/orchestrator.py:97](../../farm/agents/orchestrator.py#L97)):

```python
class Route(BaseModel):
    behavior: Literal["answer", "refuse", "clarify"]
    agents: list[AgentName]
    reply: str
```

Here it returns `answer` with `["orders", "delivery"]`. The class also repairs nonsense. A refusal that names a specialist has the specialist removed (line 113), so the graph never has to wonder.

**3. `specialist` runs Orders** ([farm/graph.py:223](../../farm/graph.py#L223)). Orders is not handed the raw message. It gets a brief built by `_brief` (line 132):

```
Context from the shop system (not written by the customer):
- Customer id: 1
- Customer name: Avery Stone
- Postcode on file: M5V 2T6
- A delivery specialist will look up delivery slots right after you. ... do not call confirm_order in this turn ...

Earlier in this conversation (for reference only):
- Customer: Do you have tomatoes?
- Assistant: Yes, we have tomatoes in stock. ...

Customer message:
Order 2 kg of them and 2 jars of wildflower honey, delivered Friday morning.
```

That is how "them" is understood, and why Orders creates draft order 5 but does not ask for a yes yet.

**4. `specialist` runs Delivery.** Its brief includes what Orders found. It looks up M5V and finds the Friday morning slot, which has `slot_id` 2.

**5. `plan` adds a step** ([farm/graph.py:248](../../farm/graph.py#L248)). Both planned steps are done, Delivery ran last, and this conversation has an open draft. So `plan` appends one more Orders step. This is code deciding, not a model.

**6. `specialist` runs Orders again.** This time the brief carries Delivery's tool results, including `"slot_id": 2`. Orders calls `set_delivery_slot(5, 2)` ([farm/tools/orders.py:400](../../farm/tools/orders.py#L400)), which checks the slot has a place and the order reaches the $20.00 minimum. Then it calls `confirm_order`.

**7. The pause.** `confirm_order` in the Orders agent stops the whole graph with `interrupt()` and hands back the question you saw in step 4 of "Try it yourself". `chat()` returns it with `awaiting_confirmation: true`.

**8. The customer says yes.** `chat()` sees the pause and does not route this message. It passes "yes" straight to the waiting code check:

```python
if snapshot.interrupts:
    # A confirmation is pending: this message is the customer's answer.
    question = snapshot.interrupts[0].value["question"]
    out = graph.invoke(
        Command(resume=message, update={"messages": [AIMessage(question), HumanMessage(message)]}),
        config,
    )
```

`is_explicit_yes("yes")` is true, so the real confirm runs. Inside its transaction it re-checks stock and now also the slot ([farm/tools/orders.py:351](../../farm/tools/orders.py#L351)).

**9. `combine` produces the reply** ([farm/graph.py:260](../../farm/graph.py#L260)). Because Orders spoke last and already knew what Delivery found, its answer is used alone (`_answers_to_show`, line 170).

## Decisions and why

**The router answers in a fixed shape, not free text.** The alternative was to let the model write "send to orders" and parse it. A fixed shape cannot be half right. I checked the method on all three candidate models before building on it, because one common way of forcing a shape is rejected by the newer Claude models. The model's own structured-output feature (`method="json_schema"`) works on all three.

**Each specialist keeps its own memory, and is also shown the recent conversation.** Its own memory holds its tool results, which is how Orders remembers order 5. The first version stopped there, and my first real trial failed: Orders did not know what "them" meant, because the tomatoes had been discussed with Inventory. Now every brief includes the last six messages.

**Orders runs twice for "order and deliver".** The spec says Orders then Delivery. But the slot can only be saved after Delivery finds it, and only Orders may write. The alternative was to run Delivery first, which contradicts the spec, or to let Delivery write, which breaks the rule that only Orders touches the orders tables. The cost is one extra model call on those messages.

**The second Orders step is decided by code.** It is added only when a draft created in this conversation is still open. A quote plus a delivery question does not trigger it.

**The merge step cannot change a number.** A model that rewrites two answers could turn $4.50 into $4.00. `safe_combine` ([farm/agents/orchestrator.py:173](../../farm/agents/orchestrator.py#L173)) collects every number in the merged text and requires each to appear in a specialist's answer. If one does not, the merged text is dropped and the two answers are shown one after the other.

**The customer is asked once, by code.** You chose this. Before, the model asked "shall I confirm?" and then the code asked again. Now Orders goes straight to the pause, and the summary the customer agrees to is built from the database.

**A slot is refused below the zone minimum, and the customer's postcode is read by code.** Both your choices. The minimum lives in `set_delivery_slot`, so no wording can talk the assistant past it.

**The slot is checked twice, with an advisory lock.** Two customers can both hold a draft for the last place on Friday. The check at confirm time decides who gets it. The Orders database role may not update the slots table, so it cannot lock a slot row. An advisory lock (a named lock that Postgres keeps for the length of a transaction) does the same job without widening the role's permissions.

**A conversation belongs to one customer.** If a second customer id uses the same conversation id, the request is turned away. Without this, someone else could answer "yes" to a pending order.

## Words to know

- **Orchestrator / router.** The part that reads a message and decides who handles it. It answers nothing itself.
- **Graph.** A set of steps (nodes) and the rules for moving between them. LangGraph runs it and saves its progress.
- **State.** The data the graph carries between steps: the conversation, the plan, the answers so far. `ChatState` at [farm/graph.py:74](../../farm/graph.py#L74).
- **Thread.** One saved conversation. The `conversation_id` you send to `/chat` is the thread's name.
- **Checkpointer.** The component that saves the state after every step. It is what makes memory and the pause possible.
- **Structured output.** Making a model reply in an exact shape that code can read, here the `Route` class.
- **Endpoint.** One address of a web service, such as `POST /chat`.
- **Advisory lock.** A lock in Postgres that is tied to a number you choose, not to a row.
- Interrupt and resume are explained in [task-4-orders.md](task-4-orders.md).

## How it is tested

```bash
.venv/bin/python -m pytest -q
```

Result with the API key set: `384 passed in 120.33s`. Without it: `353 passed, 31 skipped in 26.36s`.

What the new tests protect:

- **The routing decision is always consistent.** A refusal never names a specialist; an unknown specialist is rejected.
- **The orchestrator stays powerless.** A test reads its source and fails if it ever imports the tools or the database.
- **Specialists run in order and see each other's findings.**
- **Refusals and questions call no specialist.** The fake specialists in those tests would fail if they were called.
- **Memory.** The router sees earlier turns, a specialist remembers its own, and two conversations do not leak into each other.
- **The pause.** An order stops for a yes. "yes" confirms. "ok", "no" and the injection text do not. Another customer cannot answer.
- **The merge step.** A changed number is thrown away ([tests/test_routing.py:211](../../tests/test_routing.py#L211)).
- **The delivery slot.** Full slot refused, order below minimum refused with the shortfall, slot re-checked at confirm, cancelling frees the place.
- **`/chat`.** Bad requests get a 422, and an internal error never leaks its message.

The live tests run the 30-message routing set ([tests/test_routing.py:655](../../tests/test_routing.py#L655)) and four whole conversations on a real model, checking the database afterwards.

**Routing eval result**, 30 messages, two runs per model:

| Model | Correct | Typical time per message | Cost per 1,000 messages |
| --- | --- | --- | --- |
| Haiku 5.5 | 30/30, 30/30 | 0.8 s | $0.13 |
| Sonnet 5.5 | 30/30, 30/30 | 0.8 to 1.0 s | $2.68 |
| Opus 5.5 | 30/30, 30/30 | 1.0 to 1.3 s | $5.32 |

What is **not** tested, and what to be careful about:

- **The 100% flatters the router.** I wrote the routing prompt and the routing set, so the prompt's rules line up with the set's categories. 30 messages is a small sample. A fair test needs messages written by someone who has not read the prompt.
- **The comparison only covers routing.** It says nothing about which model writes better answers or uses tools more reliably as a specialist. That is Task 6b.
- **Wording is checked by eye, not by test.** Two muddled replies only showed up when I tried the real endpoint. The judge in Task 6b is meant to catch these.
- **Two customers confirming onto the same last slot at the same instant** is covered by the lock, but there is no test that actually runs them in parallel, as there is for stock.

## Still open

- **Model choice.** On this evidence Haiku 5.5 is enough for routing at a fraction of the cost. `/chat` uses Haiku by default (`FARM_MODEL` changes it). The decision for the specialists should wait for Task 6b.
- **Ownership.** Any customer can still read or cancel any order number. Fixing it means the order tools must know who is asking, which changes signatures in the spec.
- **Memory is lost on restart** and specialists' histories grow without limit. Both matter for deployment in Task 7.
- **A delivery slot can only be set on a draft.** A confirmed order cannot be moved to another day; it must be cancelled and reordered.
- **The delivery fee is shown but not stored.** The order total excludes it.
- **Speed.** An order with delivery makes about seven model calls and took several seconds per turn in my trial. Fine for a demo, slow for a shop.
- **Not merged or pushed.** The work is on `task/orchestrator`.

## Check yourself

1. The customer types "yes" while an order is waiting for confirmation. Which model reads that message first?
2. Why does Orders run twice for "order tomatoes and deliver Friday"?
3. The merge step rewrites "$4.50" as "$4.00". What does the customer see, and why?
4. Why does the brief say "not written by the customer" above the customer id?
5. Two customers each have a draft for the last Friday place. Both say yes. What happens to the second one, and which lines of code decide it?
6. All three models scored 30 out of 30. Why is that weaker evidence than it looks?

## Answers

1. None. `chat()` sees the pending pause and passes the text to `is_explicit_yes`, which is ordinary code. Only after the order is confirmed does the Orders model write a reply.
2. The slot has to be saved on the order, and only Orders may write to orders. But the slot is not known until Delivery has looked it up. So Orders makes the draft, Delivery finds the slot, and Orders comes back to save it and ask for the yes.
3. They see the two original answers, one after the other. `safe_combine` found a number (4.00) that no specialist stated and threw the merged text away.
4. To help the model tell system facts from customer text. It is a hint, not a lock: the real protection is that the rules that matter (the yes, the stock, the slot, the minimum) are enforced in code.
5. It is refused with "the delivery slot is now full", the order stays a draft and no stock is taken. The check at [farm/tools/orders.py:351](../../farm/tools/orders.py#L351) runs inside the confirm transaction after `_lock_slot` (line 157) has made the second customer wait for the first.
6. The same person wrote the prompt and the test messages, and there are only 30. The prompt may fit the test without fitting real customers.
