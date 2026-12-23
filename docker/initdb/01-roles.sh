#!/bin/bash
# Runs once, when the database volume is first created.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
     -v airflow_pw="$AIRFLOW_DB_PASSWORD" -v dash_pw="$DASHBOARD_DB_PASSWORD" <<'SQL'
create role airflow login password :'airflow_pw';
create database airflow owner airflow;
create role dashboard_ro login password :'dash_pw';
alter role dashboard_ro set default_transaction_read_only = on;
alter role dashboard_ro set statement_timeout = '30s';
SQL
