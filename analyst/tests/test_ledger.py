"""The caveat ledger's code: which entries an answer must disclose, how a missing one is added, the
books-figure lock, the check on queries that filter out a finding's record, and the lineage rewrite."""

from analyst import answers, ledger, lineage, onboard, review
from analyst.model import FakeModel


def _entry(refs, amount=1000.0, verified=True, on_measure=True, inside=True, kind="onboarding_finding",
           detail="Billed twice.", via="record", customer=""):
    """One ledger entry."""
    return {"id": "x", "type": kind, "refs": list(refs), "customer": customer, "overlap_amount": amount,
            "overlap_count": len(refs), "detail": detail, "on_measure": on_measure, "verified": verified,
            "inside": inside, "via": via}


def test_only_verified_entries_on_the_measure_inside_the_figure_are_required():
    assert ledger.required(_entry(["INV/1"]))
    assert not ledger.required(_entry(["INV/1"], verified=False))
    assert not ledger.required(_entry(["INV/1"], on_measure=False))
    assert not ledger.required(_entry(["INV/1"], inside=False))


def test_an_entry_is_covered_when_a_caveat_names_one_of_its_records():
    a, b = _entry(["INV/2026/00089", "INV/2026/00096"]), _entry(["S00010"])
    assert ledger.uncovered([a, b], ["inv/2026/00096 is a deposit."]) == [b]
    assert ledger.uncovered([a, b], ["INV/2026/00096 and S00010."]) == []


def test_a_longer_reference_does_not_cover_a_shorter_one():
    assert ledger.uncovered([_entry(["S00010"])], ["S000101 was cancelled."]) != []


def test_a_customer_level_entry_is_covered_by_the_customers_name():
    e = _entry(["Acme Ltd"], via="customer", customer="Acme Ltd")
    assert ledger.uncovered([e], ["acme ltd is archived but still owes."]) == []
    assert ledger.uncovered([_entry(["Acme Ltd"], via="customer", customer="Acme Ltd")], ["Nothing."])


def test_optional_entries_are_never_added_by_code():
    caveats, marked = ledger.enforce([_entry(["INV/1"], verified=False)], [])
    assert caveats == [] and marked[0]["covered_by"] == ""


def test_a_missing_required_entry_is_added_from_the_template():
    e = _entry(["INV/2026/00089", "INV/2026/00096"], amount=99550, detail="Two deposits are owed back. They are not revenue.")
    caveats, marked = ledger.enforce([e], ["Something else entirely."])
    assert caveats == ["Something else entirely.",
                       "INV/2026/00089, INV/2026/00096 (99,550.00 of this figure): Two deposits are owed back. "
                       "They are not revenue."]
    assert marked[0]["covered_by"] == "code"
    caveats, marked = ledger.enforce([e], ["INV/2026/00089 is a deposit, 99,550.00 of it."])
    assert len(caveats) == 1 and marked[0]["covered_by"] == "reviewer"


def test_a_long_list_of_references_and_a_long_detail_are_cut():
    first = "The first sentence says what happened to the order, " * 3 + "in full."
    e = _entry([f"INV/{i}" for i in range(9)], detail=first + " " + "x " * 200)
    line = ledger.line(e)
    assert "INV/5 and 3 more (" in line and "INV/6" not in line
    assert line.endswith(first)
    assert ledger.trim("Short. " + "y " * 300, 300).endswith("y...")  # no late sentence end: cut at a word


def test_without_an_amount_the_line_counts_records():
    assert "(2 records in this figure)" in ledger.line(_entry(["A1", "A2"], amount=None))


def test_more_missing_entries_than_room_are_grouped_and_the_cap_holds():
    missing = [_entry([f"INV/{i}"], amount=1000 - i, kind="tax_inside_total" if i > 3 else "onboarding_finding")
               for i in range(20)]
    caveats, marked = ledger.enforce(missing, [f"Reviewer caveat {i}." for i in range(10)])
    assert len(caveats) <= ledger.MAX_CAVEATS
    text = " ".join(caveats)
    assert all(f"INV/{i}" in text for i in range(ledger.REFS_SHOWN))
    assert all(m["covered_by"] == "code" for m in marked)


def test_a_full_reviewer_list_gives_way_to_a_required_entry():
    caveats, _ = ledger.enforce([_entry(["INV/9"])], [f"Caveat {i}." for i in range(14)])
    assert len(caveats) == 14 and caveats[-1].startswith("INV/9 (1,000.00")


def test_caveats_are_capped_at_about_400_characters_at_a_sentence():
    first = "A deposit of 12,000 on INV/2026/00089 is owed back to the customer, " * 3 + "so it is not revenue."
    caveats, _ = ledger.enforce([], [first + " " + "y" * 500])
    assert caveats == [first]


def test_the_ledger_text_marks_what_must_be_disclosed():
    text = ledger.lines([_entry(["INV/2026/00089", "INV/2026/00096"], amount=99550),
                         _entry(["P1"], verified=False, kind="payment_not_posted")])
    assert "[MUST DISCLOSE, verified finding] inside this figure: INV/2026/00089, INV/2026/00096, 99,550.00 of it." in text
    assert "[optional, payment not posted]" in text


# --- the books figure leads ---

def test_a_restated_answer_must_start_with_the_books_figure():
    assert review.revised(60735, "60,735 on the books; 53,350 without PBNK1/2026/00061")
    assert review.revised(60735, "53,350 without PBNK1/2026/00061; 60,735 on the books") is None
    assert review.revised("855.58 on INV/2026/00076", "855.58 on INV/2026/00076, of which 55.58 is a fee")
    assert review.revised(81, "Books: 81 won; 80 without the test account")


def test_the_first_figure_reads_past_references_and_dates():
    assert review.first_number("INV/2026/00089 and S00010 on 2026-10-05: 1,250.50") == 1250.50
    assert review.first_number(["855.58", "INV/76"]) == 855.58
    assert review.first_number("none") is None


def test_a_corrected_figure_put_first_becomes_a_caveat_line():
    assert review.corrected_line("53,350 without PBNK1/2026/00061") == "Without PBNK1/2026/00061: 53,350."
    assert review.corrected_line("81.00% excluding the two supplier purchases.") == \
        "Excluding the two supplier purchases: 81.00%."
    assert review.corrected_line("Really 12") == "Corrected figure, not the books figure: Really 12."


def test_the_review_node_moves_a_corrected_headline_into_a_caveat(monkeypatch):
    from analyst import graph
    from analyst.domain import Domain

    dom = Domain(name="t", title="t", dsn="", executor="test", schemas=["marts"], as_of=None,
                 issues="marts.data_issues", investigate=False)

    class _C:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(Domain, "connect", lambda self: _C())
    monkeypatch.setattr(graph.reviewing, "gather", lambda *a, **k: {"issues": "- x", "records": "", "wide": True,
                                                                    "verified": 0, "names": []})
    model = FakeModel([{"decision": "query", "sql": "select 1", "reason": "r"},
                       {"status": "answer", "answer": 60735, "explanation": "Cash in was 60,735."},
                       {"caveats": ["PBNK1/2026/00061 pays another company's invoice."],
                        "answer": "53,350 without PBNK1/2026/00061"}])
    monkeypatch.setattr(graph.sqltool, "prepare", lambda d, c: None)
    monkeypatch.setattr(graph.sqltool, "run", lambda d, c, q, **k: {"ok": True, "rows": [{"cash": 60735}]})
    out = graph.ask(graph.build(dom, model, context=False, with_review=True, max_lookups=0), "Cash in?", "lock")
    assert out["answer"] == 60735
    assert out["caveats"][0] == "Without PBNK1/2026/00061: 53,350."
    assert out["lineage"] == "fallback" and out["ledger"] == []


# --- a query must not filter out what a finding names ---

KNOWN = {"refs": {"inv/2026/00101", "acme ltd", "s00010"}, "ids": {"invoice": {101}, "customer": {7}}}


def test_a_filter_leaving_out_a_record_a_finding_names_is_caught():
    for sql in ["select sum(amount) from t where invoice_ref <> 'INV/2026/00101'",
                "select sum(amount) from t where invoice_ref != 'INV/2026/00101'",
                "select sum(amount) from t where invoice_ref not in ('INV/2026/00101', 'INV/2026/00102')",
                "select sum(amount) from t where customer_name not ilike '%acme%'",
                "select sum(amount) from t where customer_name not like 'Acme%'",
                "select sum(amount) from t where customer_name is distinct from 'Acme Ltd'",
                "select sum(amount) from t where invoice_id <> 101",
                "select sum(amount) from t where customer_key not in (7, 8)"]:
        assert answers.excluded_records("How much did we bill?", answers.negative_filters(sql), KNOWN), sql


def test_status_and_type_filters_and_unnamed_records_are_left_alone():
    for sql in ["select sum(amount) from t where state <> 'cancel' and move_type != 'out_refund'",
                "select sum(amount) from t where invoice_ref <> 'INV/2026/00999'",
                "select sum(amount) from t where invoice_id <> 102",
                "select sum(amount) from t where customer_name = 'Acme Ltd'",
                "select sum(amount) from t where not (state = 'draft')"]:
        assert answers.excluded_records("How much did we bill?", answers.negative_filters(sql), KNOWN) == [], sql


def test_a_question_that_names_the_record_or_asks_to_exclude_it_may_filter_it():
    filters = answers.negative_filters("select sum(amount) from t where invoice_ref <> 'INV/2026/00101'")
    assert answers.excluded_records("What did we bill, other than INV/2026/00101?", filters, KNOWN) == []
    assert answers.excluded_records("What did we bill excluding the deposit?", filters, KNOWN) == []
    assert answers.excluded_records("What did we bill?", filters, {"refs": set(), "ids": {}}) == []


# --- lineage ---

COLS = {"intermediate.int_invoices": [("invoice_id", "integer"), ("customer_key", "integer"), ("amount", "numeric")],
        "marts.revenue_by_customer": [("customer_key", "integer"), ("source_invoice_ids", "ARRAY")],
        "staging.stg_deals": [("deal_id", "integer"), ("is_won", "boolean")]}


def test_a_simple_aggregate_is_rewritten_to_list_its_records():
    out = lineage.rewrite("select count(*) from staging.stg_deals where is_won group by is_won order by 1", COLS)
    assert out == 'SELECT "stg_deals".deal_id AS deal_id FROM staging.stg_deals WHERE is_won'
    out = lineage.rewrite("select sum(open) from marts.revenue_by_customer", COLS)
    assert "UNNEST(\"revenue_by_customer\".source_invoice_ids) AS invoice_id" in out


def test_shapes_that_pick_groups_or_rows_go_to_the_model():
    for sql in ["select customer_key from marts.revenue_by_customer order by customer_key limit 1",
                "select customer_key, sum(amount) from intermediate.int_invoices group by 1 having sum(amount) > 5",
                "with x as (select 1) select * from x",
                "select deal_id from staging.stg_deals union select deal_id from staging.stg_deals",
                "select count(*) from (select 1 from staging.stg_deals) q",
                "select 1 from marts.unknown_table"]:
        assert lineage.rewrite(sql, COLS) is None, sql


def test_records_must_carry_an_integer_id():
    assert lineage.collect([{"invoice_id": 3, "customer_key": None}, {"invoice_id": 1, "customer_key": 4}]) == \
        {"invoice": [1, 3], "customer": [4]}
    assert lineage.collect([{"name": "x"}]) is None
    assert lineage.collect([{"invoice_id": "INV/1"}]) is None
    assert lineage.collect([]) == {}


class _Dom:
    schemas = ["marts", "intermediate", "staging"]
    columns = COLS
    executor = "test"


def test_the_model_writes_the_records_query_and_gets_one_repair(monkeypatch):
    ran = []

    def run(dom, conn, sql, max_rows=200):
        ran.append((sql, max_rows))
        return {"ok": False, "error": "boom"} if len(ran) == 1 else {"ok": True, "rows": [{"invoice_id": 5}]}

    monkeypatch.setattr(lineage.sqltool, "run", run)
    monkeypatch.setattr(lineage.sqltool, "prepare", lambda d, c: None)
    model = FakeModel([{"records_sql": "select bad"}, {"records_sql": "select invoice_id from intermediate.int_invoices"}])
    got = lineage.trace(_Dom(), None, model, "sys", "Top customer?",
                        "select customer_key from marts.revenue_by_customer order by 1 limit 1")
    assert got == {"figure_records": {"invoice": [5]}, "lineage": "model",
                   "lineage_sql": "select invoice_id from intermediate.int_invoices"}
    assert ran[0][1] == lineage.ROWS and "FAILED: boom" in model.prompts[1]


def test_a_records_query_that_never_works_falls_back(monkeypatch):
    monkeypatch.setattr(lineage.sqltool, "run", lambda d, c, s, max_rows=200: {"ok": True, "rows": [{"n": 1}]})
    monkeypatch.setattr(lineage.sqltool, "prepare", lambda d, c: None)
    model = FakeModel([{"records_sql": "select 1 as n"}, {"records_sql": "select 1 as n"}])
    got = lineage.trace(_Dom(), None, model, "sys", "q",
                        "select customer_key from marts.revenue_by_customer order by 1 limit 1")
    assert got["lineage"] == "fallback" and "no integer id column" in model.prompts[1]


def test_a_trace_to_cash_gets_every_reference_and_date_the_rows_hold():
    from analyst import domain as domains

    ids = domains.load("finance").identifiers
    rows = [{"deal_name": "Riverside survey", "closed_on": "2026-03-01", "order_ref": "S00010",
             "invoice_ref": "INV/2026/00012", "invoice_date": "2026-03-05", "payment_ref": "PBNK1/2026/00031",
             "payment_date": "2026-04-02", "amount": 13580.0}]
    got = answers.missing_identifiers(ids, "Follow the Riverside survey deal through to cash.", rows,
                                      "Riverside survey was won, ordered on S00010 and paid in full: 13,580.")
    assert got == {"invoice_ref": ["INV/2026/00012"], "payment_ref": ["PBNK1/2026/00031"],
                   "closed_on": ["2026-03-01"], "invoice_date": ["2026-03-05"], "payment_date": ["2026-04-02"]}
    assert answers.missing_identifiers(ids, "How much did Riverside pay?", rows, 13580.0) == {}


# --- deeper findings ---

def test_a_finding_keeps_what_happened_what_it_means_and_whose_money_it_is():
    known = {"inv/2026/00001": [{"kind": "invoice", "id": 1, "ref": "INV/2026/00001", "customer_key": 2}]}
    f = onboard.valid({"refs": ["INV/2026/00001"], "affects": ["cash"], "amount": 7385, "detail": "Pays a sister's bill.",
                       "what_happened": "Received 7,385 on 2026-03-02", "means": "Cash is 7,385 too high",
                       "whose": "Harbor Ltd, the sister company"}, known)
    assert onboard.full_detail(f) == ("Pays a sister's bill. What happened: Received 7,385 on 2026-03-02. "
                                      "What it means: Cash is 7,385 too high. Whose money it is: Harbor Ltd, "
                                      "the sister company.")


def test_what_a_finding_means_is_not_held_to_the_rows_its_check_returns():
    rows = [{"invoice_ref": "INV/2026/00001", "amount": 7385.0}]
    f = {"refs": ["INV/2026/00001"], "amount": 7385, "detail": "INV/2026/00001 paid 7,385.",
         "what_happened": "Paid 7,385 on 2026-03-02.", "means": "Cash without it is 52,615.00."}
    assert onboard.verify(f, rows)[0]
    assert not onboard.verify({**f, "what_happened": "Paid 7,000 first."}, rows)[0]


def test_a_billed_outside_order_row_is_required_but_an_ordinary_detector_row_is_not():
    """A structural detector row (an invoice the order does not list) must be disclosed; other detector rows stay optional."""
    cols = {k: f"{k}_ids" for k in ledger.KINDS}
    figure = {"invoice": {7}, "payment": set(), "order": set(), "deal": set(), "customer": set()}
    primary = [(7, 620.0, "c1", [], [], [7], [])]
    for kind, expect in (("billed_outside_order_list", True), ("possible_duplicate_invoice", False)):
        item = {"issue_type": kind, "entity_ref": "INV/7", "customer_name": "C", "detail": "x", "affects": ["billed"],
                cols["invoice"]: [7]}
        e = ledger._entry(item, figure, set(), primary, "billed", {"billed"}, True, True)
        assert e is not None and ledger.required(e) is expect
