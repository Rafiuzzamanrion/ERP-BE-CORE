#!/bin/sh
# Runs once, on an empty data volume. Creates the two roles and two databases.
#   erp_owner  owns the databases and runs migrations
#   erp_app    the API, worker and consumer; row level security applies to it
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v owner_password="$ERP_OWNER_PASSWORD" -v app_password="$ERP_APP_PASSWORD" <<'SQL'
CREATE ROLE erp_owner LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE PASSWORD :'owner_password';
CREATE ROLE erp_app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB PASSWORD :'app_password';
CREATE DATABASE erp OWNER erp_owner;
CREATE DATABASE erp_test OWNER erp_owner;
REVOKE ALL ON DATABASE erp, erp_test FROM PUBLIC;
GRANT CONNECT ON DATABASE erp, erp_test TO erp_app;
SQL

for db in erp erp_test; do
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$db" <<'SQL'
ALTER SCHEMA public OWNER TO erp_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO erp_app;
SQL
done
