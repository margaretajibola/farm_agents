# Project: Meadowbrook Farm Assistant

## What this is
A multi-agent assistant for a fictional farm shop. An orchestrator routes customer messages to three specialists (inventory, orders, delivery). Portfolio project and practice for spec-first, parallel agent development.

## Stack
- Backend: Python 3.11+, FastAPI, LangGraph (supervisor pattern), LangChain
- Database: Postgres on Neon (synthetic data only)
- Web UI: Next.js (TypeScript), chat page that calls the FastAPI backend
- Tests: pytest, plus an eval suite in `evals/`

## Layout
- `db/` schema.sql, roles.sql, seed.py
- `farm/tools/` one file per domain (inventory.py, delivery.py, orders.py)
- `farm/agents/` one file per agent (inventory.py, delivery.py, orders.py, orchestrator.py)
- `farm/api.py` FastAPI app
- `evals/` test cases and runner
- `web/` Next.js app
- `docs/` SPEC.md and TASKS.md (read both before starting any task)

## Commands
- Run API: `uvicorn farm.api:app --reload`
- Test: `pytest`
- Evals: `python -m evals.run`
- Web: `cd web && npm run dev`

## Interfaces (do not change without updating docs/SPEC.md)
- Every tool is a plain Python function with type hints and a docstring, wrapped for LangChain in the agent file.
- Every specialist file exposes `build_agent(model) -> Runnable`.
- Tools return JSON-serializable dicts. Errors return `{"error": "..."}`, never raise to the model.

## Rules
- Spec first. If a task is not in docs/TASKS.md, ask before building it.
- One task per branch or worktree. Do not touch files outside your task's list.
- Prices, stock and delivery fees come from tools, never from the model's memory.
- Reads use the `farm_readonly` role. Only the orders tools use `farm_orders`.
- An order is only confirmed after an explicit customer yes. Never confirm on the model's own judgment.
- Every task ends with passing tests. Evals must not regress.
- Every task ends with a recap. Once the tests pass, use the `task-recap` skill to write `docs/recaps/task-<number>-<name>.md`, and do not start the next task until the owner has read it.

## Never do
- Commit secrets or `.env`. Use `.env.example` with placeholders.
- Change the schema without a migration file.
- Use real customer data. Synthetic only.
- Put the write database URL in the web app.

## Current decisions
- 2026-12-01: fictional farm, LangGraph supervisor, Next.js UI plus FastAPI, parallel build for tasks 2 to 4.
- 2026-12-07: Anthropic is the model provider (`langchain-anthropic`, key in `ANTHROPIC_API_KEY`). Which Claude model each agent uses is still open (see docs/SPEC.md).
- 2026-12-08: order status is answered by the Orders agent (only it can read an order). Orders gets a new tool `set_delivery_slot(order_id, slot_id)`, built in Task 5, so a delivery slot is saved on the order. No discounts in version 1.
- 2026-12-09: `set_delivery_slot` refuses an order below the zone minimum and a full slot. The orchestrator reads the customer's name and postcode in code and passes them to the specialists. The customer is asked to confirm once, by the code-controlled pause, not by the model.
