"""Round 6 rules: a reviewer's fix of a misread replaces the draft only when every figure is in rows the
books returned, and a record whose date was moved out of a figure's span must be disclosed."""

import datetime as dt

from analyst import ledger
from analyst import review as reviewing


def test_a_misread_fix_is_backed_only_by_figures_the_books_returned():
    rows = ['[{"invoice_ref": "INV/2026/00012", "amount_open": 4853.45, "amount_open_in_invoice_currency": 89500.0}]']
    assert reviewing.backed("INV/2026/00012 is open: 89,500.00 MXN (4,853.45 USD), due 2026-11-02.", rows)
    assert not reviewing.backed("INV/2026/00012 is open: 90,000.00 MXN.", rows)
    assert reviewing.backed("3 deals are open.", ["[]"])  # a small count is read off the rows
    assert not reviewing.backed("", rows)


def test_month_span_covers_whole_months():
    assert ledger._month_span([dt.date(2026, 3, 2), dt.date(2026, 3, 28)]) == (dt.date(2026, 3, 1), dt.date(2026, 3, 31))
    assert ledger._month_span([None]) is None


def test_a_deal_moved_out_of_the_figures_month_is_a_required_entry(monkeypatch):
    def fake_q(conn, sql, params):
        if "stg_deals" in sql:
            return [(dt.date(2026, 3, 2),), (dt.date(2026, 3, 30),)]
        if "int_record_changes" in sql and params["kind"] == "deal":
            return [(3, "Kingsway renewal", "2026-03-09 16:00:00", "2026-10-19 16:00:00", dt.date(2026, 10, 20)),
                    (4, "Inside anyway", "2026-03-05", "2026-03-20", dt.date(2026, 3, 21)),
                    (5, "Moved in", "2026-05-01", "2026-03-15", dt.date(2026, 5, 2)),
                    (1, "Counted", "2026-02-01", "2026-04-01", dt.date(2026, 4, 2))]
        return []

    monkeypatch.setattr(reviewing, "_q", fake_q)
    figure = {k: set() for k in ledger.KINDS}
    figure["deal"] = {1, 2}
    found = [{"verified": True, "deal_ids": [3], "detail": "Renamed and its close date moved."}]
    out = ledger.moved_out(None, figure, found)
    assert [e["refs"] for e in out] == [["Kingsway renewal"]]
    e = out[0]
    assert ledger.required(e) and "2026-03-09" in e["detail"] and "Renamed" in e["detail"]
    assert "later change" in ledger.line(e)


def test_net_lines_read_a_figure_with_its_currency_and_give_the_figure_without_all():
    a = {"verified": True, "on_measure": True, "inside": True, "refs": ["PBNK1/2026/00186"], "overlap_amount": 15944.30}
    b = {"verified": True, "on_measure": True, "inside": True, "refs": ["PBNK1/2026/00175"], "overlap_amount": 52545.00}
    out = ledger.net_lines([a, b], "", "267,692.19 CAD")
    assert out[-1] == "Figure with all 2 corrected together: 199,202.89."
    assert len(out) == 3
