#!/bin/zsh
# The whole CI, on this machine: the same checks as .github/workflows/ci.yml,
# which now only runs once a week (Monday) as a second opinion on a clean machine.
#
#   ./scripts/ci-local.sh
#
# Every check runs on its own copy of the demo stack, so your own stack is never
# touched: Odoo 17 installed in build/odoo-ci and serving on port 8169 (episodes
# on 8170), and the databases acme_ci (the source Voight freezes), warehouse_ci, adsdemo_ci, vtgolden_ci and
# vte_ci_*, with the reader roles clearledger_reader_ci and ads_reader_ci. The
# script refuses to start if any of those names is a real one or already exists,
# and on exit, on a failure and on INT or TERM it stops its Odoo servers and drops
# exactly what it created. It needs Python 3.11 and a Postgres server reached as
# PGHOST (default the /tmp socket) and PGUSER (default odoo), a role that can
# create databases and roles; without them every check is skipped and listed.
#
# On success it records the tree it checked in build/ci-local.passed, and the
# pre-push hook (scripts/hooks/pre-push) lets that exact tree through without
# running everything again.
set -euo pipefail

repo_folder="${0:A:h:h}"
cd "$repo_folder"

# The real stack's names: a database, role, port or the real Odoo folder.
# The same list as REAL_NAMES in clearledger/real_names.py; tests/test_real_names.py fails when they differ.
real_names=(acme warehouse adsdemo vtgolden vte_ clearledger_reader ads_reader 8069 8070 8072 .odoo)
# Prints the first real name in a setting's value and succeeds, or fails when there is none.
# A path inside this repository is read from the repository down, so a clone under a folder such
# as /Users/x/acme/ is not refused for that folder's name. The rest is percent-decoded (URI form),
# lowercased, and split on = : / ' " ? & @ and spaces, so key-value, quoted and URI forms of a DSN
# are all read. A number loses its leading zeros, so port 08069 is 8069.
real_word() {
  local value="${1//$repo_folder\//}" word code decoded=""
  # Only %XX pairs are decoded, once, as libpq does; a backslash stays a plain character.
  while [[ "$value" =~ '%([0-9A-Fa-f][0-9A-Fa-f])' ]]; do
    code="16#$match[1]"
    decoded+="${value[1,MBEGIN-1]}${(#)code}"
    value="${value[MEND+1,-1]}"
  done
  value="$decoded$value"
  for word in ${(s: :)${(L)value}//[=:\/\'\"?&@]/ }; do
    [[ "$word" == <-> ]] && word="$(( 10#$word ))"
    if (( ${real_names[(Ie)$word]} )); then
      echo "$word"
      return 0
    fi
  done
  return 1
}
# Runs real_word on values it must accept and values it must refuse, with a repository under a
# folder named like a real database. ./scripts/ci-local.sh --self-test runs only this.
self_test() {
  local repo_folder=/Users/x/acme/clearledger value want got failed=0
  local -a cases=(
    "host=/tmp dbname=warehouse_ci user=odoo" ""
    "dbname='warehouse_ci'" ""
    'dbname="acme_ci" user=odoo' ""
    "postgresql://odoo@/warehouse_ci?host=/tmp" ""
    "postgresql://odoo@localhost:5432/adsdemo_ci?user=odoo&sslmode=disable" ""
    "/Users/x/acme/clearledger/build/odoo-ci" ""
    "http://localhost:8169" ""
    "vte_ci_" ""
    "postgresql://odoo@/%77arehouse_ci?host=/tmp" ""
    "08169" ""
    "host=/tmp dbname=warehouse user=odoo" warehouse
    "dbname='warehouse'" warehouse
    'dbname="acme" user=odoo' acme
    "postgresql://odoo@/warehouse?host=/tmp" warehouse
    "postgresql://odoo@localhost:5432/acme" acme
    "postgresql:///x_ci?user=ads_reader&host=/tmp" ads_reader
    "/Users/x/acme/clearledger/.odoo" .odoo
    "/Users/x/acme/elsewhere/odoo" acme
    "http://localhost:8069" 8069
    "/Users/x/acme/clearledger/.ODOO" .odoo
    "CLEARLEDGER_READER" clearledger_reader
    "postgresql://odoo@/%77arehouse?host=/tmp" warehouse
    'host=/tmp\c dbname=warehouse' warehouse
    "postgresql://odoo@/%41CME?host=%2Ftmp" acme
    "08069" 8069
    "http://localhost:08069" 8069
  )
  for value want in "${cases[@]}"; do
    got="$(real_word "$value")" || got=""
    if [[ "$got" != "$want" ]]; then
      echo "ci-local self-test: '$value' gave '$got', expected '$want'"
      failed=1
    fi
  done
  return $failed
}
if [[ "${1:-}" == --self-test ]]; then
  self_test
  echo "ci-local self-test passed."
  exit 0
fi
self_test || { echo "ci-local: the guard's own self-test failed; refusing to run."; exit 1; }

mkdir -p build
rm -f build/ci-local.passed
# Read before the checks run, so a commit made meanwhile is never recorded
# as tested. Untracked files count: they are tested but not pushed.
tested_tree=""
[[ -z "$(git status --porcelain)" ]] && tested_tree="$(git rev-parse 'HEAD^{tree}')"

export PGHOST="${PGHOST:-/tmp}" PGUSER="${PGUSER:-odoo}"
# The CI's own names. They are set here, not taken from your environment.
export ODOO_HOME="$repo_folder/build/odoo-ci" ODOO_DB=acme_ci ODOO_HTTP_PORT=8169
export ODOO_URL="http://localhost:8169" VOIGHT_ODOO_PORT=8170
export VOIGHT_GOLDEN_DB=vtgolden_ci VOIGHT_DB_PREFIX=vte_ci_ VOIGHT_SOURCE_DB=acme_ci
export CLEARLEDGER_PGDATABASE=warehouse_ci CLEARLEDGER_PGHOST="$PGHOST" CLEARLEDGER_PGUSER="$PGUSER"
export CLEARLEDGER_DSN="host=$PGHOST dbname=warehouse_ci user=$PGUSER"
export ANALYST_ADS_DSN="host=$PGHOST dbname=adsdemo_ci user=$PGUSER"
export REMIT_TEST_ADMIN_DSN="host=$PGHOST dbname=postgres user=$PGUSER"
export CLEARLEDGER_READER_ROLE=clearledger_reader_ci ANALYST_ADS_READER_ROLE=ads_reader_ci
export CLEARLEDGER_DRILL_ODOO_STOP="scripts/odoo-local.sh stop"
export CLEARLEDGER_DRILL_ODOO_START="scripts/odoo-local.sh start"
ci_dbs=(acme_ci warehouse_ci adsdemo_ci vtgolden_ci)
ci_roles=(clearledger_reader_ci ads_reader_ci)

# Fail fast: every setting the ten checks read must be set here, and no part of it may be one of
# the real names (real_word above). The code falls back to those names when a setting is missing,
# so a missing one would reach the real stack.
settings=(PGHOST PGUSER ODOO_HOME ODOO_DB ODOO_HTTP_PORT ODOO_URL VOIGHT_ODOO_PORT VOIGHT_GOLDEN_DB
  VOIGHT_DB_PREFIX VOIGHT_SOURCE_DB CLEARLEDGER_PGDATABASE CLEARLEDGER_PGHOST CLEARLEDGER_PGUSER
  CLEARLEDGER_DSN ANALYST_ADS_DSN REMIT_TEST_ADMIN_DSN CLEARLEDGER_READER_ROLE ANALYST_ADS_READER_ROLE
  CLEARLEDGER_DRILL_ODOO_STOP CLEARLEDGER_DRILL_ODOO_START)
for setting in "${settings[@]}"; do
  value="${(P)setting:-}"
  [[ -n "$value" ]] || { echo "ci-local: $setting is not set; refusing to run."; exit 1; }
  if word="$(real_word "$value")"; then
    echo "ci-local: $setting resolves to the real name $word; refusing to run."
    exit 1
  fi
done

checks=(
  "Odoo 17 install and the demo company"
  "Simulated year, load, every dbt model and check"
  "Voight against a frozen copy of this Odoo"
  "Tests"
  "Analyst agent tests"
  "Four-step walkthrough"
  "Monitors"
  "Failure drills"
  "Dataset build, with leakage checks"
  "Remit against this Odoo"
)
port_free() { curl -s -m 2 -o /dev/null "http://localhost:$1/" || [[ $? == 7 ]]; }
sql() { psql -X -q -At -d postgres -c "$1"; }

skip_reason=""
if ! command -v python3.11 > /dev/null; then
  skip_reason="needs Python 3.11"
elif ! command -v pg_isready > /dev/null || ! command -v psql > /dev/null || ! pg_isready -q; then
  skip_reason="needs a Postgres server at PGHOST and its psql tool"
fi
if [[ -n "$skip_reason" ]]; then
  for c in "${checks[@]}"; do echo "SKIPPED ($skip_reason): $c"; done
  echo "Local CI passed."
  echo "Skipped here ($skip_reason), covered by the weekly hosted run:"
  printf '  %s\n' "${checks[@]}"
  exit 0
fi

# Refuse to start rather than touch anything that is not this run's own.
existing="$(sql "select string_agg(datname, ' ') from pg_database where datname in ('${(j:',':)ci_dbs}') or datname like 'vte\_ci\_%'")"
existing+="$(sql "select string_agg(rolname, ' ') from pg_roles where rolname in ('${(j:',':)ci_roles}')")"
if [[ -n "$existing" ]]; then
  echo "ci-local: these already exist, so they are not this run's to drop: $existing"
  echo "If an earlier run was killed, drop them by hand, then run again."
  exit 1
fi
for port in "$ODOO_HTTP_PORT" "$VOIGHT_ODOO_PORT"; do
  port_free "$port" || { echo "ci-local: port $port is in use; refusing to run."; exit 1; }
done

cleaned=false
cleanup() {
  $cleaned && return
  cleaned=true
  scripts/odoo-local.sh stop || true
  if [[ -f "$ODOO_HOME/voight-server.pid" ]]; then
    kill "$(cat "$ODOO_HOME/voight-server.pid")" 2> /dev/null || true
    rm -f "$ODOO_HOME/voight-server.pid"
  fi
  local db role
  for db in "${ci_dbs[@]}" $(sql "select datname from pg_database where datname like 'vte\_ci\_%'"); do
    # An autovacuum worker inside the database refuses a role that is not a superuser; it leaves in moments.
    local tries=0 error=""
    until error="$(dropdb --if-exists --force "$db" 2>&1)"; do
      (( ++tries < 40 )) || { echo "Could not drop database $db: $error"; break; }
      sleep 0.25
    done
  done
  for role in "${ci_roles[@]}"; do
    sql "drop role if exists $role" || echo "Could not drop role $role"
  done
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT
trap 'cleanup; exit 143' TERM

[[ -d .venv ]] || python3.11 -m venv .venv
.venv/bin/pip install -q -r requirements.txt

echo "${checks[1]}"
[[ -x "$ODOO_HOME/venv/bin/odoo" ]] || scripts/odoo-local.sh install
scripts/odoo-local.sh reset

echo "${checks[2]}"
createdb warehouse_ci
.venv/bin/python -m clearledger.demo

echo "${checks[3]}"
.venv/bin/python -m voight freeze
.venv/bin/python -m voight build
VOIGHT_LIVE=1 .venv/bin/python -m pytest -q voight

echo "${checks[4]}"
.venv/bin/python -m pytest -q

echo "${checks[5]}"
[[ -d .venv-analyst ]] || python3.11 -m venv .venv-analyst
.venv-analyst/bin/pip install -q -r requirements.txt -r analyst/requirements.txt
.venv-analyst/bin/python -m analyst.ads.simulate --admin-dsn "host=$PGHOST dbname=postgres user=$PGUSER"
ANALYST_TESTS=1 ANALYST_TESTS_NEED_DB=1 .venv-analyst/bin/python -m pytest -q analyst

echo "${checks[6]}"
CLEARLEDGER_ANALYST_PYTHON=.venv-analyst/bin/python .venv/bin/python -m engagement walkthrough --json build/walkthrough.json

echo "${checks[7]}"
.venv/bin/python -m clearledger.cli monitor

echo "${checks[8]}"
.venv/bin/python -m clearledger.drills

echo "${checks[9]}"
.venv/bin/python eval/build.py > /dev/null
.venv/bin/python eval/run.py ask --split test --provider stub

echo "${checks[10]}"
.venv/bin/python -m remit run --mode shadow
.venv/bin/python -m remit.simulate --out build/simulation-ci.json
REMIT_LIVE=1 .venv/bin/python -m pytest -q remit/tests/test_live_odoo.py

# The dataset build and the drills rewrite committed files (README "Run it").
# shortcut: restores only eval and drills, extend the list if another check starts writing tracked files.
[[ -n "$tested_tree" ]] && git checkout -- eval drills

# Only a clean tree is recorded.
[[ -n "$tested_tree" ]] && echo "$tested_tree" > build/ci-local.passed
echo "Local CI passed."
