"""The ledger's entries for problems a figure leaves out, and the note on documents that are no record here."""

from analyst import ledger, review


def figure(**ids):
    return {k: set(ids.get(k, ())) for k in ledger.KINDS}


def finding(issue_id, affects, verified=True, **ids):
    item = {"issue_type": "onboarding_finding", "issue_id": issue_id, "affects": affects, "verified": verified,
            "entity_ref": ", ".join(r for r, _ in ids.values()), "detail": "Refunded twice; owes 2,400 back.",
            "customer_name": "Tillamook", "records": []}
    for kind, (ref, rid) in ids.items():
        item[review.FINDING_ID_COLUMNS[kind]] = [rid]
        item["records"].append({"kind": kind, "id": rid, "ref": ref})
    return item


# Two paid invoices (nothing open) and one open one; the open total reads invoices 1 to 3.
PRIMARY = [(1, 0, 7, [], [], [1], []), (2, 0, 7, [], [], [2], []), (3, 500, 8, [], [], [3], [])]


def test_a_refund_owed_back_on_paid_invoices_is_still_disclosed_with_what_is_open():
    item = finding(1, ["cash", "open"], invoice=("INV/1", 1), payment=("PAY/9", 9))
    e = ledger._entry(item, figure(invoice=[1, 2, 3], payment=[9]), set(), PRIMARY, "open", {"open"}, True, True,
                      loose={9})
    assert e["none_on_it"] and e["inside"] and ledger.required(e)
    assert "its records carry none of this figure" in ledger.line(e)
    caveats, marked = ledger.enforce([e], ["Open is mostly one customer."])
    assert any("INV/1" in c for c in caveats) and marked[0]["covered_by"] == "code"


def test_a_receipt_applied_to_nothing_bears_on_what_is_open_whatever_the_finding_says_it_affects():
    item = finding(5, ["cash", "counts"], payment=("PAY/9", 9))
    e = ledger._entry(item, figure(invoice=[1, 2, 3], payment=[9]), set(), PRIMARY, "open", {"open"}, True, True,
                      loose={9})
    assert e["none_on_it"] and e["on_measure"] and ledger.required(e)
    late = ledger._entry(item, figure(invoice=[1, 2, 3], payment=[9]), set(), PRIMARY, "past_due", {"past_due"},
                         True, True, loose={9})
    assert late is None


def test_a_problem_on_paid_invoices_with_no_loose_money_stays_out_of_what_is_open():
    settled = finding(2, ["cash", "open"], invoice=("INV/2", 2), payment=("PAY/8", 8))
    assert ledger._entry(settled, figure(invoice=[1, 2, 3]), set(), PRIMARY, "open", {"open"}, True, True,
                         loose={9}) is None
    unverified = finding(3, ["open"], verified=False, invoice=("INV/2", 2), payment=("PAY/9", 9))
    assert ledger._entry(unverified, figure(invoice=[1, 2, 3]), set(), PRIMARY, "open", {"open"}, True, True,
                         loose={9}) is None


def test_on_a_measure_that_counts_every_record_a_problem_with_no_match_stays_out():
    item = finding(3, ["cash"], payment=("PAY/9", 9))
    cash = [(5, 100, 7, [], [], [], [5])]
    assert ledger._entry(item, figure(payment=[5, 9]), set(), cash, "cash", {"cash"}, True, True) is None


def test_a_company_wide_figure_lists_verified_problems_on_its_measure_outside_it_as_optional():
    item = finding(4, ["deals"], deal=("Gorge audit", 40))
    won = [(1, 10, 7, [], [1], [], [])]
    e = ledger._entry(item, figure(deal=[1, 2]), set(), won, "deals", {"deals"}, True, True, outside_ok=True)
    assert e["outside"] and not e["inside"] and not ledger.required(e)
    assert "outside this figure" in ledger.lines([e])
    # Not for an answer about one customer, nor for a figure cut to a period (outside_ok off).
    assert ledger._entry(item, figure(deal=[1, 2]), set(), won, "deals", {"deals"}, False, True, outside_ok=True) is None
    assert ledger._entry(item, figure(deal=[1, 2]), set(), won, "deals", {"deals"}, True, True) is None


def test_outside_entries_need_the_figures_own_measure_and_list_its_own_kind_first():
    won = [(1, 10, 7, [], [1], [], [])]
    cash_only = finding(6, ["cash", "counts"], payment=("PAY/9", 9))
    assert ledger._entry(cash_only, figure(deal=[1]), set(), won, "deals", {"deals", "counts"}, True, True,
                         outside_ok=True) is None
    deal = ledger._entry(finding(7, ["deals"], deal=("Gorge audit", 40)), figure(deal=[1]), set(), won, "deals",
                         {"deals"}, True, True, outside_ok=True)
    order = ledger._entry(finding(8, ["deals", "billed"], order=("S00010", 10)), figure(deal=[1]), set(), won,
                          "deals", {"deals"}, True, True, outside_ok=True)
    assert deal["same_kind"] and not order["same_kind"]


def test_a_staging_table_or_an_order_by_is_not_a_measure():
    assert review._measures("select count(*) from staging.stg_deals where is_won") == {"deals", "counts"}
    assert "deals" not in review._measures("select invoice_ref, amount from intermediate.int_invoices order by 1")
    assert "past_due" in review._measures("select late_1_30 from marts.receivables_aging")


def test_a_name_filter_inside_lower_still_names_the_customer():
    sql = "select * from marts.deal_to_cash where lower(customer_name) like '%coos%'"
    assert not review._company_wide(sql, [{}])


def test_a_query_cut_to_a_period_is_told_apart_from_one_over_all_the_books():
    assert review.cut_to_period("select sum(amount) from p where payment_date >= '2026-04-01'")
    assert review.cut_to_period("select count(*) from d where extract(month from closed_on) = 9")
    assert not review.cut_to_period("select sum(expected_revenue) from marts.deal_to_cash")


class Conn:
    """Answers the two lookups: which references are records, and which memos name a reference."""
    autocommit = True

    def __init__(self, own, named):
        self.own, self.named, self.sql, self.params = own, named, "", {}

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params):
        self.sql, self.params = sql, params

    def fetchall(self):
        if "ilike" in self.sql:
            ref = self.params["like"].strip("%")
            return [(where,) for where in self.named.get(ref, [])]
        return [(1,)] if self.params["ref"] in self.own else []


def test_a_document_named_only_in_a_memo_is_reported_as_not_held():
    conn = Conn(own={"inv/2026/00011"}, named={"FS-2207": ["PBNK1/2026/00061"]})
    notes = review.foreign_references(conn, "What did invoice FS-2207 bill, and was INV/2026/00011 paid?")
    assert len(notes) == 1 and "FS-2207" in notes[0] and "PBNK1/2026/00061" in notes[0]


def test_a_reference_the_books_hold_or_that_nothing_names_gives_no_note():
    conn = Conn(own={"inv/2026/00011"}, named={})
    assert review.foreign_references(conn, "Was INV/2026/00011 paid? And AB-1234?") == []
    assert review.foreign_references(conn, "How much was billed on 2026-10-27?") == []
