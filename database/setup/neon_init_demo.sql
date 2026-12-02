-- Standalone SQL bootstrap for Neon Free Demo Target Database (Data Plane)
-- Run AFTER schema/01_init_demo.sql and seed script (02_seed_benchmark.sql or 01_seed_smoke.sql):
--   psql "$NEON_DEMO_ADMIN_URL" -f database/schema/01_init_demo.sql
--   psql "$NEON_DEMO_ADMIN_URL" -f database/seeds/02_seed_benchmark.sql
--   psql "$NEON_DEMO_ADMIN_URL" -v readonly_password='YOUR_GENERATED_READONLY_PASSWORD' -f database/setup/neon_init_demo.sql

\set ON_ERROR_STOP on

SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'querylens_readonly') AS should_create \gset
\if :should_create
    CREATE ROLE querylens_readonly WITH LOGIN PASSWORD :'readonly_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
\endif

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO querylens_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO querylens_readonly;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT ON TABLES TO querylens_readonly;
