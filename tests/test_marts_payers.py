"""Two more things real books do, on their own small invented company (see fixture_world.py): a party that
paid money in but was never invoiced, and a credit note left open past its date. Skipped without a
Postgres to make a scratch database in, or without dbt."""

from decimal import Decimal

import pytest
from fixture_world import World, build_world, drop_world


def build() -> World:
    w = World()
    w.partner(1, "Alpha Builders")
    w.invoice(101, "INV/101", 1, "2026-05-01", "2026-06-01", 1000, 1000)
    w.invoice(102, "RINV/102", 1, "2026-05-10", "2026-05-10", 200, 200, kind="out_refund")
    # A founder's loan booked as a customer receipt: money in, no invoice anywhere.
    w.partner(2, "Sigma Founder")
    w.payment(2001, 2, 5000, "2026-04-02", [])
    return w


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    conn = build_world(build(), tmp_path_factory.mktemp("dbt"))
    if conn is None:
        pytest.skip("no scratch Postgres or no dbt here")
    yield conn
    drop_world(conn)


def test_a_party_that_paid_but_was_never_invoiced_still_has_its_cash_counted(db):
    row = db.execute("select invoiced, paid, open, cash_received, invoice_count, source_invoice_ids "
                     "from marts.revenue_by_customer where customer_name = 'Sigma Founder'").fetchone()
    assert row == (0, 0, 0, Decimal(5000), 0, [])
    top = db.execute("select customer_name from marts.revenue_by_customer "
                     "order by cash_received desc limit 1").fetchone()[0]
    assert top == "Sigma Founder"


def test_a_credit_note_is_never_past_due(db):
    row = db.execute("select days_past_due, amount_past_due from intermediate.int_invoices "
                     "where invoice_ref = 'RINV/102'").fetchone()
    assert row == (0, 0)
    total = db.execute("select sum(amount_past_due) from intermediate.int_invoices where days_past_due > 0").fetchone()[0]
    assert total == Decimal(1000)


def test_a_trace_of_a_payer_with_no_invoices_adds_up(db):
    from clearledger.trace import trace
    out = trace(db, "revenue_by_customer", "Sigma Founder")
    assert "DOES NOT ADD UP" not in out, out
