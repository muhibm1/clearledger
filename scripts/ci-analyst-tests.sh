#!/usr/bin/env bash
# Runs the analyst's tests that need no warehouse, in an environment of their own: its packages do not fit
# together with dbt's (see .github/workflows/ci.yml).
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -d .venv-analyst ]] || "$(command -v python3.11 || echo python3)" -m venv .venv-analyst
.venv-analyst/bin/python -m pip install --quiet -r requirements.txt -r analyst/requirements.txt
ANALYST_TESTS=1 TEST_PYTHON=.venv-analyst/bin/python exec scripts/ci-tests.sh analyst
