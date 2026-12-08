"""Records the books hold as cancelled that a figure leaves out: a finding on one makes it required, the rest are optional."""

import datetime as dt

from analyst import ledger
from analyst import review as reviewing


def _fake(monkeypatch, rows):
    def fake_q(conn, sql, params):
        if "from staging.stg_invoices where invoice_id" in sql:
            return [(dt.date(2026, 3, 2),), (dt.date(2026, 3, 30),)]
        if "state in ('cancel', 'draft')" in sql:
            return rows
        return []
    monkeypatch.setattr(reviewing, "_q", fake_q)


def _figure():
    f = {k: set() for k in ledger.KINDS}
    f["invoice"] = {1, 2}
    return f


def test_a_valid_invoice_cancelled_as_a_duplicate_is_required_and_restored_in_the_figure(monkeypatch):
    _fake(monkeypatch, [(7, "INV/2026/0007", "cancel", dt.date(2026, 3, 10), 5, None, 1200.0),
                        (8, "INV/2026/0008", "cancel", dt.date(2026, 3, 11), 5, "cancelled, dup", 300.0),
                        (9, "INV/2025/0001", "cancel", dt.date(2025, 3, 10), 5, None, 50.0),
                        (1, "INV/2026/0001", "cancel", dt.date(2026, 3, 3), 5, None, 10.0)])
    found = [{"verified": True, "invoice_ids": [7], "affects": ["billed"], "detail": "It was valid, not a duplicate."}]
    out = ledger.excluded(None, _figure(), "billed", {"billed"}, True, found, set())
    req = [e for e in out if ledger.required(e)]
    assert [e["refs"] for e in req] == [["INV/2026/0007"]] and "valid" in req[0]["detail"]
    assert ledger.net_lines(req, "", "10,000.00")[0] == "Figure with INV/2026/0007 (1,200.00): 11,200.00."
    other = [e for e in out if not ledger.required(e)]
    assert len(other) == 1 and other[0]["refs"] == ["INV/2026/0008"]  # the other year and the counted one are skipped


def test_a_cancelled_record_of_another_customer_is_skipped_for_a_customer_figure(monkeypatch):
    _fake(monkeypatch, [(8, "INV/2026/0008", "cancel", dt.date(2026, 3, 11), 6, None, 300.0)])
    assert ledger.excluded(None, _figure(), "billed", {"billed"}, False, [], {5}) == []
