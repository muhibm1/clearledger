#!/usr/bin/env bash
# Runs the tests that need no Odoo and no warehouse, under names of their own, so your stack is never
# touched. With a Postgres at PGHOST (default the /tmp socket) as PGUSER (default odoo), the tests that make
# throwaway databases run too. scripts/end-to-end.sh and the weekly run cover the rest.
set -euo pipefail
cd "$(dirname "$0")/.."
export PGHOST="${PGHOST:-/tmp}" PGUSER="${PGUSER:-odoo}"
export ODOO_HOME="$PWD/build/odoo-ci" ODOO_DB=acme_ci ODOO_HTTP_PORT=8169 ODOO_URL=http://localhost:8169
export VOIGHT_ODOO_PORT=8170 VOIGHT_GOLDEN_DB=vtgolden_ci VOIGHT_DB_PREFIX=vte_ci_ VOIGHT_SOURCE_DB=acme_ci
export CLEARLEDGER_PGDATABASE=warehouse_ci CLEARLEDGER_PGHOST="$PGHOST" CLEARLEDGER_PGUSER="$PGUSER"
export CLEARLEDGER_DSN="host=$PGHOST dbname=warehouse_ci user=$PGUSER"
export ANALYST_ADS_DSN="host=$PGHOST dbname=adsdemo_ci user=$PGUSER"
export REMIT_TEST_ADMIN_DSN="host=$PGHOST dbname=postgres user=$PGUSER"
export CLEARLEDGER_READER_ROLE=clearledger_reader_ci ANALYST_ADS_READER_ROLE=ads_reader_ci
export DBT_SEND_ANONYMOUS_USAGE_STATS=false
if [[ -n "${CI:-}" ]] && ! psql -w -X -d postgres -c "select 1" > /dev/null; then
  echo "No Postgres to test with. On GitHub that is a mistake in the workflow."
  exit 1
fi
"${TEST_PYTHON:-.venv/bin/python}" -m pytest -q "$@"
