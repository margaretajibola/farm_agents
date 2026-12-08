# Tasks

Order: Task 1 first (alone). Tasks 2, 3, 4 and 6a in parallel, each on its own branch. Then 5, 6b, 7.

## Task 1: Foundation (sequential, do first)
- **Goal:** database, seed data, shared helpers, and the contracts the parallel tasks depend on.
- **Files:** `db/schema.sql`, `db/roles.sql`, `db/seed.py`, `farm/db.py`, `farm/models.py`, `.env.example`, `requirements.txt`, `tests/test_db.py`
- **Done when:** schema and seed load on a clean database, both roles exist and are tested (readonly cannot write), `farm/db.py` exposes `read_conn()` and `orders_conn()`, tool stubs with the signatures from SPEC.md exist and raise `NotImplementedError`.
- **Merge before starting tasks 2 to 4.**

## Task 2: Inventory agent (parallel)
- **Files:** `farm/tools/inventory.py`, `farm/agents/inventory.py`, `tests/test_inventory.py`
- **Done when:** the three inventory tools pass tests (in stock, out of stock, unknown product, seasonal, fuzzy name like "tomatos"), and `build_agent(model)` answers 10 sample questions correctly.

## Task 3: Delivery agent (parallel)
- **Files:** `farm/tools/delivery.py`, `farm/agents/delivery.py`, `tests/test_delivery.py`
- **Done when:** tools pass tests (served and unserved postcode, full slot, minimum order, fee), and `build_agent(model)` answers 10 sample questions correctly.

## Task 4: Orders agent (parallel)
- **Files:** `farm/tools/orders.py`, `farm/agents/orders.py`, `tests/test_orders.py`
- **Done when:** tools pass tests (price calculation, draft, confirm only from draft, double confirm blocked, stock decrement in one transaction, concurrent stock check, cancel), and the agent never confirms without the confirmation step.

## Task 5: Orchestrator (after 2, 3, 4)
- **Files:** `farm/agents/orchestrator.py`, `farm/graph.py`, `farm/api.py`, `tests/test_routing.py`, plus `set_delivery_slot` in `farm/tools/orders.py`, `farm/agents/orders.py` and `tests/test_orders.py`
- **Done when:** routing eval is at least 95%, multi-intent messages run specialists in order, out-of-scope gets a refusal, FastAPI endpoint `/chat` works with conversation memory.

## Task 6: Evals
- **6a (parallel, with tasks 2 to 4):** write the labeled routing set and scenario files in `evals/cases/` from SPEC.md. No code dependency. `tests/test_eval_cases.py` checks the files are well formed.
- **6b (after 5):** runner, database state checks, results CSV in `evals/results/`.
- **Done when:** one command runs everything and prints a summary by category.

## Task 7: Web UI, README, deployment
- **Files:** `web/`, `README.md`, `docs/architecture.png`
- **Done when:** chat page works against the deployed API, shows which agent answered and which tools ran, README has a screenshot and results.

## Parallel setup (git worktrees)
```
git worktree add ../farm-inventory -b task/inventory
git worktree add ../farm-delivery  -b task/delivery
git worktree add ../farm-orders    -b task/orders
```
Run one Claude Code session in each folder. Give each session its task block, plus SPEC.md and CLAUDE.md. Merge one at a time and run `pytest` after each merge.

## Review checklist per task
- Diff only touches the task's files
- Tests pass and cover the failure cases listed
- No hardcoded prices, stock or secrets
- Tool signatures match SPEC.md
