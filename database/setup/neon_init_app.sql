-- Standalone SQL bootstrap for Neon Free Application Database (Control Plane)
-- Usage:
--   psql "$NEON_APP_ADMIN_URL" -v runtime_password='YOUR_GENERATED_RUNTIME_PASSWORD' -f database/setup/neon_init_app.sql
-- Do NOT pass plain app owner credentials to runtime traffic; runtime MUST connect as querylens_runtime.

\set ON_ERROR_STOP on

CREATE EXTENSION IF NOT EXISTS pgcrypto;

SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'querylens_runtime') AS should_create \gset
\if :should_create
    CREATE ROLE querylens_runtime WITH LOGIN PASSWORD :'runtime_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
\endif

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO querylens_runtime;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO querylens_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO querylens_runtime;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO querylens_runtime;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO querylens_runtime;
