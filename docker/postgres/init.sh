#!/bin/bash
# Creates the application role. It must NOT be a superuser:
# PostgreSQL ignores Row-Level Security for superusers.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" <<-EOSQL
  CREATE ROLE ${APP_DB_USER} LOGIN PASSWORD '${APP_DB_PASSWORD}' NOSUPERUSER NOBYPASSRLS NOCREATEROLE;
  CREATE DATABASE ${APP_DB_NAME} OWNER ${APP_DB_USER};
EOSQL
