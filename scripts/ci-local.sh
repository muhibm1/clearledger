#!/bin/zsh
# The whole CI, on this machine: the same checks as .github/workflows/ci.yml,
# which now only runs once a week (Monday) as a second opinion on a clean machine.
#
#   ./scripts/ci-local.sh
#
# Every check runs on the demo stack: Odoo 17 from source, the simulated year,
# the warehouse and the ads demo. That needs Python 3.11, a Postgres server, and
# your word that the run may drop and rebuild the acme, warehouse and adsdemo
# databases on it (CLEARLEDGER_CI_RESET_DBS=1). Without them every check is
# skipped and listed at the end; the weekly hosted run covers them.
# Connection settings are the ones scripts/odoo-local.sh uses: PGHOST (default
# the /tmp socket) and PGUSER (default odoo), and the variables in README "Run it".
#
# On success it records the tree it checked in build/ci-local.passed, and the
# pre-push hook (scripts/hooks/pre-push) lets that exact tree through without
# running everything again.
set -euo pipefail

repo_folder="${0:A:h:h}"
cd "$repo_folder"
mkdir -p build
rm -f build/ci-local.passed
# Read before the checks run, so a commit made meanwhile is never recorded
# as tested. Untracked files count: they are tested but not pushed.
tested_tree=""
[[ -z "$(git status --porcelain)" ]] && tested_tree="$(git rev-parse 'HEAD^{tree}')"

export PGHOST="${PGHOST:-/tmp}" PGUSER="${PGUSER:-odoo}"
export ANALYST_ADS_DSN="${ANALYST_ADS_DSN:-host=$PGHOST dbname=adsdemo user=$PGUSER}"
export REMIT_TEST_ADMIN_DSN="${REMIT_TEST_ADMIN_DSN:-host=$PGHOST dbname=postgres user=$PGUSER}"
export CLEARLEDGER_DRILL_ODOO_STOP="scripts/odoo-local.sh stop"
export CLEARLEDGER_DRILL_ODOO_START="scripts/odoo-local.sh start"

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
skip_reason=""
if ! command -v python3.11 > /dev/null; then
  skip_reason="needs Python 3.11"
elif ! command -v pg_isready > /dev/null || ! pg_isready -q; then
  skip_reason="needs a Postgres server at PGHOST"
elif [[ "${CLEARLEDGER_CI_RESET_DBS:-}" != 1 ]]; then
  skip_reason="needs CLEARLEDGER_CI_RESET_DBS=1, it rebuilds the acme, warehouse and adsdemo databases"
fi

if [[ -n "$skip_reason" ]]; then
  for c in "${checks[@]}"; do echo "SKIPPED ($skip_reason): $c"; done
else
  [[ -d .venv ]] || python3.11 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt

  echo "${checks[1]}"
  [[ -x .odoo/venv/bin/odoo ]] || scripts/odoo-local.sh install
  scripts/odoo-local.sh reset

  echo "${checks[2]}"
  dropdb --if-exists warehouse
  createdb warehouse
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
fi

# Only a clean tree is recorded.
[[ -n "$tested_tree" ]] && echo "$tested_tree" > build/ci-local.passed
echo "Local CI passed."
if [[ -n "$skip_reason" ]]; then
  echo "Skipped here ($skip_reason), covered by the weekly hosted run:"
  printf '  %s\n' "${checks[@]}"
fi
