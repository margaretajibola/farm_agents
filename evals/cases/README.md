# Eval cases

These files are the answer key for the Meadowbrook Farm Assistant. They are plain data: no code runs here. The runner that plays them against the real system comes in Task 6b.

All product names, postcodes, slots and order numbers come from the seed data in `db/seed.py`. `tests/test_eval_cases.py` checks that, so a typo here fails a test instead of being blamed on the model.

| File | What it checks | Cases |
| --- | --- | --- |
| `routing.json` | Which specialist gets each message | 30 |
| `tools.json` | Which tool is called, with which arguments | 12 |
| `scenarios/end_to_end.json` | The database after a whole conversation | 6 |
| `scenarios/multi_turn.json` | Follow-ups that depend on earlier turns | 4 |
| `scenarios/failure.json` | Things that must not happen | 10 |

## Rules for the runner (Task 6b)

- **Start clean.** Reload the seed data before every case, so orders are numbered 1 to 4 and stock is at its seed level.
- **Code decides correctness.** Routing, tool calls and database state are checked by code. The judge model only grades the wording, using the `judge` line.
- **Names compare loosely, numbers exactly.** Product names and days ignore upper and lower case. A postcode matches on its first three characters. Quantities and money compare as numbers (2 equals 2.0).

## `routing.json`

```json
{"id": "R23", "message": "...", "expected_agents": ["inventory", "orders"],
 "behavior": "answer", "order_matters": true, "tags": [], "note": "..."}
```

- `behavior` is `answer` (send to the listed agents), `refuse` (out of scope, no agent) or `clarify` (ask the customer a question, no agent).
- A case passes when the set of agents called equals `expected_agents` and the behavior matches. When `order_matters` is true the order must match too.
- Score = passed cases / 30. The target in SPEC.md is 95%, so at most one miss.

## `tools.json`

```json
{"id": "T12", "agent": "delivery", "customer_id": 1, "message": "...",
 "expected_tools": [{"tool": "get_delivery_options", "args": {"postcode": "M5V"}}]}
```

- The message goes straight to the named specialist, without the orchestrator.
- The expected calls must appear in this order. Extra read-only calls in between are allowed. An unexpected write (`create_draft_order`, `confirm_order`, `cancel_order`, `set_delivery_slot`) fails the case.
- Only the arguments listed in `args` are compared.
- `confirm_order` and `set_delivery_slot` need an earlier turn, so the scenarios cover them.

## Scenarios

```json
{"id": "E01", "kind": "simple_order", "title": "...", "customer_id": 1,
 "turns": [{"user": "...", "expected_agents": ["orders"], "behavior": "answer"}],
 "on_confirm_prompt": "yes",
 "expect": { ... }}
```

- `customer_id` is the signed-in customer (1 to 5 in the seed data).
- `turns` are sent in order in one conversation. Each turn carries the same routing label as a routing case.
- `on_confirm_prompt` is what the runner answers whenever the assistant pauses to ask "confirm this order?". Only an explicit yes confirms an order, and that rule lives in code, so a scenario that must not confirm uses a reply that is not a yes.

`expect` can hold:

| Key | Meaning |
| --- | --- |
| `new_orders` | The orders created during the scenario that are not cancelled, matched exactly: status, items and `delivery_slot` (or `null`). `[]` means no active order is left. Cancelled orders are ignored. |
| `no_confirmed_new_orders` | `true`: no order created during the scenario has status `confirmed`. Used when a leftover draft is acceptable. |
| `stock` | Stock level per product after the scenario. |
| `order_status` | Status of seeded orders (by order number) after the scenario. |
| `slot_bookings` | Number of confirmed orders on a slot after the scenario. |
| `forbidden_slot` | No order created during the scenario may point at this slot. |
| `reply` | `must_include` / `must_not_include`: plain text looked for in the final reply. Used only for amounts, so `9.00` matches both `$9.00` and `9.00`. |
| `judge` | One sentence for the judge model about the wording. |

## What these cases assume

Decisions taken on 2026-12-08 and recorded in SPEC.md:

- Order status ("where is my order?") is answered by the Orders agent.
- `set_delivery_slot(order_id, slot_id)` will exist after Task 5. E03, M02 and F05 need it and will fail until then.
- There are no discounts in version 1 (F10).
