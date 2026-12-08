"""Unit tests for the parts that need no Odoo and no database."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "eval"))

from build import split_of  # noqa: E402
from run import correct, parse  # noqa: E402

from clearledger.ask import grant_set_role_sql
from clearledger.sources import DOMAINS, SOURCES, table_name


def test_table_names():
    assert table_name("crm.lead") == "crm_lead"
    assert table_name("account.move") == "account_move"


def test_every_domain_is_for_a_known_source():
    assert set(DOMAINS) <= set(SOURCES)


def test_split_is_stable_and_three_way():
    assert split_of(41) == split_of(41)
    assert {split_of(k) for k in range(1, 60)} == {"train", "dev", "test"}


def test_counts_must_be_exact():
    row = {"answer_type": "count", "answer": 126}
    assert correct(row, 126) and correct(row, "126")
    assert not correct(row, 125.99)


def test_parse_reads_json_answers():
    assert parse('{"answer": 12.5}') == 12.5
    assert parse('Sure: {"answer": ["INV/1"]} done') == ["INV/1"]
    assert parse("no json here") is None


def test_money_is_right_within_a_cent():
    row = {"answer_type": "money", "answer": 100.0}
    assert correct(row, 100.004)
    assert not correct(row, 100.02)
    assert not correct(row, None)


def test_lists_must_match_exactly():
    row = {"answer_type": "set", "answer": ["INV/1", "INV/2"]}
    assert correct(row, ["INV/2", "INV/1"])
    assert not correct(row, ["INV/1"])
    assert not correct(row, "INV/1, INV/2")


def test_a_missing_source_field_stops_the_load_and_names_it():
    import pytest

    from clearledger.load import SourceChanged, _fields
    present = {f: True for f in SOURCES["crm.lead"] if f != "expected_revenue"}
    with pytest.raises(SourceChanged, match="expected_revenue"):
        _fields(present, "crm.lead")


def test_custom_fields_are_loaded_too():
    from clearledger.load import _fields
    present = {**{f: True for f in SOURCES["account.move"]}, "x_po_number": True, "x_computed": False}
    got = _fields(present, "account.move")
    assert "x_po_number" in got and "x_computed" not in got


def test_query_refuses_unsafe_server_functions_however_written():
    from clearledger.ask import unsafe_function
    assert unsafe_function("select set_config('role', 'odoo', true)") == "set_config"
    assert unsafe_function('select "set_config"(\'role\', \'odoo\', true)') == "set_config"
    assert unsafe_function("select pg_catalog.set_config/* x */('role', 'odoo', true)") == "set_config"
    assert unsafe_function("select query_to_xml('select 1', true, false, '')") == "query_to_xml"
    assert unsafe_function("select U&\"\\0073et_config\"('role', 'odoo', true)") == "U&"
    assert unsafe_function("select customer_name, settings_note from marts.revenue_by_customer") is None


def test_reader_grant_is_only_for_postgres_16_and_later():
    assert grant_set_role_sql("clearledger_reader", 150009) is None
    assert grant_set_role_sql("clearledger_reader", 160000) == "grant clearledger_reader to current_user with set true"


def test_the_totals_monitor_asks_odoo_only_for_invoices_dated_by_the_as_of_date():
    from clearledger.ask import AS_OF
    from clearledger.monitor import check_source_totals

    asked = []

    class FakeOdoo:
        def execute(self, model, method, domain, *rest, **kwargs):
            asked.append(domain)
            return [{"amount_total_signed": 100.0, "amount_residual_signed": 40.0}]

    class FakeCursor:
        def execute(self, sql):
            pass

        def fetchone(self):
            return (100, 40)

    out = check_source_totals(FakeCursor(), FakeOdoo())
    assert ("invoice_date", "<=", AS_OF) in asked[0]
    assert out[0].status == "ok"


def test_dbt_writes_its_output_outside_the_checkout(monkeypatch, tmp_path):
    from pathlib import Path

    from clearledger.pipeline import ROOT, dbt_env
    for var in ("DBT_TARGET_PATH", "DBT_LOG_PATH", "CLEARLEDGER_DBT_OUT"):
        monkeypatch.delenv(var, raising=False)
    env = dbt_env()
    assert not Path(env["DBT_TARGET_PATH"]).is_relative_to(ROOT) and not Path(env["DBT_LOG_PATH"]).is_relative_to(ROOT)
    monkeypatch.setenv("CLEARLEDGER_DBT_OUT", str(tmp_path))
    assert dbt_env()["DBT_TARGET_PATH"] == str(tmp_path / "target")
    monkeypatch.setenv("DBT_TARGET_PATH", "/somewhere/else")
    assert dbt_env()["DBT_TARGET_PATH"] == "/somewhere/else"


def test_a_payment_reconciled_later_gets_a_new_version_though_its_write_date_did_not_move():
    import datetime as dt
    from clearledger import load

    when = dt.datetime(2026, 1, 12, 9, 0, 0)

    class FakeOdoo:
        def search_read(self, model, domain, fields):
            rec = {"id": 1, "write_date": "2026-01-12 09:00:00", "reconciled_invoice_ids": [136, 225]}
            if fields != ["id", "reconciled_invoice_ids"]:
                rec["name"] = "PBNK1/2026/00001"
            out = [rec, {"id": 2, "write_date": "2026-01-13 09:00:00", "reconciled_invoice_ids": [2]}]
            wanted = [d[2] for d in domain if d[0] == "id"]
            return [r for r in out if not wanted or r["id"] in wanted[0]]

    class FakeCursor:
        def __init__(self):
            self.inserted, self.rowcount = [], 0

        def execute(self, sql, params=None):
            self.inserted += [params] if sql.startswith("insert") else []
            self.rowcount = 1

        def fetchall(self):
            return [(1, when, {"reconciled_invoice_ids": []}),
                    (2, dt.datetime(2026, 1, 13, 9), {"reconciled_invoice_ids": [2]})]

    cur = FakeCursor()
    assert load._refresh_links(FakeOdoo(), cur, "account.payment", "account_payment", ["id"], "r1") == 1
    (odoo_id, at, payload, run_id), = cur.inserted
    assert odoo_id == 1 and at == when + dt.timedelta(microseconds=1) and '"reconciled_invoice_ids": [136, 225]' in payload
    assert load._refresh_links(FakeOdoo(), FakeCursor(), "res.partner", "res_partner", ["id"], "r1") == 0
