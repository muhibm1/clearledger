"""The root conftest's guard: which settings resolve to the real stack. Pure, no environment read."""

from clearledger.real_names import real_settings, resolved_names

CI = {
    "CLEARLEDGER_DSN": "host=/tmp dbname=warehouse_ci user=odoo",
    "ANALYST_ADS_DSN": "host=/tmp dbname=adsdemo_ci user=odoo",
    "ODOO_DB": "acme_ci",
    "CLEARLEDGER_PGDATABASE": "warehouse_ci",
    "VOIGHT_GOLDEN_DB": "vtgolden_ci",
    "VOIGHT_SOURCE_DB": "acme_ci",
    "CLEARLEDGER_READER_ROLE": "clearledger_reader_ci",
    "ANALYST_ADS_READER_ROLE": "ads_reader_ci",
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
