"""A query that names a missing column is told the columns of the tables it reads."""

from analyst import sql

COLUMNS = {"intermediate.int_invoices": [("invoice_ref", "text"), ("amount_total_signed", "numeric")],
           "intermediate.int_payments": [("payment_ref", "text"), ("customer_id", "integer")]}


def test_a_missing_column_lists_the_columns_of_the_tables_read():
    out = sql.with_column_hint({"ok": False, "error": 'UndefinedColumn: column i.amount_total does not exist'},
                               "select i.amount_total from intermediate.int_invoices i", COLUMNS)
    assert "intermediate.int_invoices has invoice_ref, amount_total_signed" in out["error"]
    assert "int_payments" not in out["error"]


def test_other_errors_and_answers_are_left_as_they_are():
    ok = {"ok": True, "rows": []}
    assert sql.with_column_hint(ok, "select 1 from intermediate.int_invoices", COLUMNS) is ok
    other = {"ok": False, "error": "QueryCanceled: canceling statement due to statement timeout"}
    assert sql.with_column_hint(other, "select 1 from intermediate.int_invoices", COLUMNS) is other
    unknown = {"ok": False, "error": "UndefinedColumn: column x does not exist"}
    assert sql.with_column_hint(unknown, "select x from marts.other", COLUMNS) is unknown
