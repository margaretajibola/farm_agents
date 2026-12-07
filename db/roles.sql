-- Meadowbrook Farm Assistant: database roles (see docs/SPEC.md, "Safety").
-- Run after schema.sql, as the database owner. Safe to run more than once.
--
-- No passwords in this file. db/seed.py sets them from the
-- FARM_READONLY_PASSWORD and FARM_ORDERS_PASSWORD environment variables.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'farm_readonly') THEN
        CREATE ROLE farm_readonly LOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'farm_orders') THEN
        CREATE ROLE farm_orders LOGIN;
    END IF;
END
$$;

-- Nobody but the owner creates objects (already the default on Postgres 15+).
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO farm_readonly, farm_orders;

-- Start from nothing so a re-run always ends in the state below.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM farm_readonly, farm_orders;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM farm_readonly, farm_orders;

-- farm_readonly: select on tables and views, nothing else.
GRANT SELECT ON ALL TABLES IN SCHEMA public TO farm_readonly;

-- farm_orders: reads everything, writes orders only.
GRANT SELECT ON ALL TABLES IN SCHEMA public TO farm_orders;
GRANT INSERT ON orders, order_items TO farm_orders;
GRANT UPDATE (status, delivery_slot_id) ON orders TO farm_orders;
GRANT UPDATE (quantity, unit_price) ON order_items TO farm_orders;
-- Stock is decremented inside the confirm transaction. No insert or delete,
-- and no moving a stock row to another product.
GRANT UPDATE (quantity, updated_at) ON stock TO farm_orders;

-- Tables added by later migrations are readable by both roles.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO farm_readonly, farm_orders;
