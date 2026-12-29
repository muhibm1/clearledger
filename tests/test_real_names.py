"""The root conftest's guard: which settings resolve to the real stack. Pure, no environment read."""

import re
from pathlib import Path

from clearledger.real_names import (DSN_SETTINGS, FOLDER_SETTINGS, PLAIN_SETTINGS, PORT_SETTINGS, REAL_NAMES,
                                    real_settings, resolved_names)

END_TO_END = (Path(__file__).parents[1] / "scripts" / "end-to-end.sh").read_text()
# Settings end-to-end.sh guards that tests reach only through a checked setting, or that name no database.
NOT_CHECKED_HERE = {
    "PGHOST", "PGUSER", "CLEARLEDGER_PGHOST", "CLEARLEDGER_PGUSER",  # where Postgres is, not which database
    "ODOO_HTTP_PORT", "ODOO_URL",  # tests reach Odoo with ODOO_DB, which is checked
    "REMIT_TEST_ADMIN_DSN",  # the maintenance database, used to create throwaway ones
    "CLEARLEDGER_DRILL_ODOO_STOP", "CLEARLEDGER_DRILL_ODOO_START",  # drill commands, not run by tests
}

CI = {
    "CLEARLEDGER_DSN": "host=/tmp dbname=warehouse_ci user=odoo",
    "ANALYST_ADS_DSN": "host=/tmp dbname=adsdemo_ci user=odoo",
    "ODOO_DB": "acme_ci",
    "CLEARLEDGER_PGDATABASE": "warehouse_ci",
    "VOIGHT_GOLDEN_DB": "vtgolden_ci",
    "VOIGHT_SOURCE_DB": "acme_ci",
    "CLEARLEDGER_READER_ROLE": "clearledger_reader_ci",
    "ANALYST_ADS_READER_ROLE": "ads_reader_ci",
    "VOIGHT_DB_PREFIX": "vte_ci_",
    "ODOO_HOME": "/Users/x/acme/clearledger/build/odoo-ci",
    "VOIGHT_ODOO_PORT": "8170",
}


def test_the_ci_names_are_accepted():
    assert real_settings(CI) == []


def test_nothing_set_falls_back_to_every_real_name():
    assert {s for s, _ in real_settings({})} == set(CI)


def test_a_dsn_is_read_in_key_value_quoted_and_uri_forms():
    for dsn in ("dbname=warehouse", "dbname='Warehouse'", "postgresql://odoo@/warehouse?host=/tmp"):
        assert ("CLEARLEDGER_DSN", "warehouse") in real_settings({**CI, "CLEARLEDGER_DSN": dsn}), dsn


def test_a_dsn_without_a_database_falls_back_to_pgdatabase_then_the_default():
    assert resolved_names({**CI, "CLEARLEDGER_DSN": "host=/tmp"})["CLEARLEDGER_DSN"] == "warehouse"
    assert resolved_names({**CI, "CLEARLEDGER_DSN": "host=/tmp", "PGDATABASE": "scratch"})["CLEARLEDGER_DSN"] == "scratch"
    assert resolved_names({**CI, "ANALYST_ADS_DSN": ""})["ANALYST_ADS_DSN"] == "adsdemo"


def test_plain_settings_are_compared_lowercased():
    assert real_settings({**CI, "ODOO_DB": "ACME", "CLEARLEDGER_READER_ROLE": "Clearledger_Reader"}) == [
        ("ODOO_DB", "acme"), ("CLEARLEDGER_READER_ROLE", "clearledger_reader")]


def test_the_hosted_runner_and_the_explicit_override_allow_real_names():
    assert real_settings({"GITHUB_ACTIONS": "true"}) == []
    assert real_settings({"CLEARLEDGER_TESTS_ALLOW_REAL_NAMES": "1"}) == []
    assert real_settings({"CLEARLEDGER_TESTS_ALLOW_REAL_NAMES": "yes"}) != []


def test_voight_prefix_odoo_folder_and_episode_port_are_checked():
    assert real_settings({**CI, "VOIGHT_DB_PREFIX": "VTE_"}) == [("VOIGHT_DB_PREFIX", "vte_")]
    assert real_settings({**CI, "ODOO_HOME": "/Users/x/clearledger/.odoo"}) == [("ODOO_HOME", ".odoo")]
    assert real_settings({**CI, "VOIGHT_ODOO_PORT": "08070"}) == [("VOIGHT_ODOO_PORT", "8070")]
    unset = {k: v for k, v in CI.items() if k not in ("VOIGHT_DB_PREFIX", "ODOO_HOME", "VOIGHT_ODOO_PORT")}
    assert {s for s, _ in real_settings(unset)} == {"VOIGHT_DB_PREFIX", "ODOO_HOME", "VOIGHT_ODOO_PORT"}


def _shell_array(name):
    return set(re.search(rf"^{name}=\((.*?)\)", END_TO_END, re.M | re.S).group(1).split())


def test_the_real_names_match_end_to_end():
    assert _shell_array("real_names") == REAL_NAMES


def test_every_setting_ci_local_guards_is_checked_here_or_listed_as_not_needed():
    checked = set(PLAIN_SETTINGS) | set(DSN_SETTINGS) | set(FOLDER_SETTINGS) | set(PORT_SETTINGS)
    assert _shell_array("settings") == checked | NOT_CHECKED_HERE
    assert not checked & NOT_CHECKED_HERE
