#!/bin/sh
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -f /opt/querylens-db/schema/01_init_demo.sql
if [ "${DEMO_SEED_MODE:-benchmark}" = "smoke" ]; then
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -f /opt/querylens-db/seeds/01_seed_smoke.sql
else
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -f /opt/querylens-db/seeds/02_seed_benchmark.sql
fi

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    DO \$\$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${DEMO_DB_READONLY_USER}') THEN
            EXECUTE format(
                'CREATE ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE',
                '${DEMO_DB_READONLY_USER}',
                '${DEMO_DB_READONLY_PASSWORD}'
            );
        END IF;
    END
    \$\$;

    REVOKE CREATE ON SCHEMA public FROM PUBLIC;
    REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
    GRANT CONNECT ON DATABASE "${POSTGRES_DB}" TO "${DEMO_DB_READONLY_USER}";
    GRANT USAGE ON SCHEMA public TO "${DEMO_DB_READONLY_USER}";
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO "${DEMO_DB_READONLY_USER}";

    ALTER DEFAULT PRIVILEGES FOR ROLE "${POSTGRES_USER}" IN SCHEMA public
        GRANT SELECT ON TABLES TO "${DEMO_DB_READONLY_USER}";
EOSQL
