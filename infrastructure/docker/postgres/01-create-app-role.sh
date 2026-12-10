#!/bin/bash
# Creates the application role as a NON-superuser so Postgres row-level security
# applies to it (superusers bypass RLS). Runs once, on first database initialisation.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<-SQL
  CREATE ROLE ${RAYHR_DB_USER} WITH LOGIN PASSWORD '${RAYHR_DB_PASSWORD}' NOSUPERUSER NOBYPASSRLS;
  CREATE DATABASE ${RAYHR_DB_NAME} OWNER ${RAYHR_DB_USER};
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "${RAYHR_DB_NAME}" <<-SQL
  CREATE EXTENSION IF NOT EXISTS vector;  -- pgvector, used by the knowledge layer (Phase 6)
  ALTER SCHEMA public OWNER TO ${RAYHR_DB_USER};
SQL
