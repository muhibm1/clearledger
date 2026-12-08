"""Round 5 ledger rules: a questioned payment that lowered an open figure, a finding about the customer
itself, the books' own words for a required entry, and the figure without each required entry."""

from analyst import ledger


def _finding(**kw):
    """One verified onboarding finding, as the findings table holds it."""
    base = {"issue_id": 1, "issue_type": "onboarding_finding", "verified": True, "affects": ["open"],
            "detail": "Paid by our own consultant's card.", "customer_name": "", "records": [],
            "invoice_ids": [], "payment_ids": [], "order_ids": [], "deal_ids": [], "customer_keys": []}
    base.update(kw)
    return base


def _figure(**kw):
    """Record ids by kind for a figure."""
    out = {k: set() for k in ledger.KINDS}
    for k, v in kw.items():
        out[k] = set(v)
    return out


# primary rows on "open": (invoice id, open amount, customer key, orders, deals, invoices, payments)
OPEN_ROWS = [(10, 0.0, 7, [], [], [10], [55]), (11, 500.0, 8, [], [], [11], [])]


def test_a_questioned_payment_applied_to_a_paid_invoice_lowers_an_open_figure_and_must_be_disclosed():
    item = _finding(invoice_ids=[10], payment_ids=[55], records=[{"kind": "payment", "id": 55, "ref": "PBNK1/55"}])
    e = ledger._entry(item, _figure(invoice=[10, 11]), set(), OPEN_ROWS, "open", {"open"}, True, True,
                      applied={55: (25000.0, [10], 7)})
    assert e and e["reduces"] and e["overlap_amount"] == 25000.0 and e["refs"] == ["PBNK1/55"]
    assert ledger.required(e)
    assert "lower than it would be" in ledger.line(e)


def test_a_payment_finding_with_money_still_open_is_disclosed_by_its_open_amount_not_the_payment():
    rows = [(10, 12000.0, 7, [], [], [10], [55])]
    item = _finding(invoice_ids=[10], payment_ids=[55])
    e = ledger._entry(item, _figure(invoice=[10]), set(), rows, "open", {"open"}, True, True,
                      applied={55: (20000.0, [10], 7)})
    assert not e["reduces"] and e["overlap_amount"] == 12000.0


def test_a_questioned_payment_outside_a_narrow_figure_is_left_out():
    item = _finding(payment_ids=[55])
    e = ledger._entry(item, _figure(invoice=[11]), set(), [OPEN_ROWS[1]], "open", {"open"}, False, True,
                      applied={55: (25000.0, [10], 7)})
    assert e is None


def test_a_finding_about_the_customer_itself_covers_all_its_records_in_the_figure():
    deals = [(1, 71000.0, 7, [], [1], [], []), (2, 5000.0, 8, [], [2], [], [])]
    item = _finding(party=True, affects=["cash"], payment_ids=[77], customer_keys=[7],
                    customer_name="Caspian Meridian Shipping FZE")
    e = ledger._entry(item, _figure(deal=[1, 2]), set(), deals, "deals", {"deals"}, True, True)
    assert e and e["overlap_amount"] == 71000.0 and e["refs"] == ["Caspian Meridian Shipping FZE"]
    assert ledger.required(e)
    plain = _finding(affects=["cash"], payment_ids=[77], customer_keys=[7])
    assert ledger._entry(plain, _figure(deal=[1, 2]), set(), deals, "deals", {"deals"}, True, True) is None


def test_the_books_own_words_are_quoted_when_the_caveats_barely_echo_them():
    e = {"refs": ["PBNK1/77"], "verified": True, "on_measure": True, "inside": True, "overlap_amount": 15480.0,
         "notes": [("PBNK1/77", "Wire blocked by the bank under OFAC screening: owner matches an SDN listing")]}
    lines = ledger.quote_lines([e], "PBNK1/77 was not received.")
    assert len(lines) == 1 and "SDN listing" in lines[0]
    assert ledger.quote_lines([e], "PBNK1/77 was blocked under OFAC screening; the owner matches an SDN listing.") == []


def test_the_figure_without_each_required_entry_is_given_by_code():
    e = {"refs": ["PBNK1/77"], "verified": True, "on_measure": True, "inside": True, "overlap_amount": 15480.0}
    assert ledger.net_lines([e], "", 338416.88) == ["Figure without PBNK1/77 (15,480.00): 322,936.88."]
    assert ledger.net_lines([e], "real receipts were 322,936.88", 338416.88) == []
    assert ledger.net_lines([e], "", "Calderwood, 284,750") == []
    paid = {**e, "reduces": True, "overlap_amount": 25000.0}
    assert ledger.net_lines([paid], "", 100000) == ["Figure with PBNK1/77 (25,000.00): 125,000.00."]


def test_enforce_adds_the_quote_and_the_net_figure_after_the_caveats():
    e = {"id": "x", "type": "onboarding_finding", "refs": ["PBNK1/77"], "customer": "", "verified": True,
         "on_measure": True, "inside": True, "via": "record", "overlap_amount": 15480.0, "overlap_count": 1,
         "detail": "Blocked wire.",
         "notes": [("PBNK1/77", "Wire blocked by the bank under OFAC screening: owner matches an SDN listing")]}
    caveats, _ = ledger.enforce([e], ["PBNK1/77 never arrived."], 338416.88)
    assert caveats[0] == "PBNK1/77 never arrived."
    assert any("SDN listing" in c for c in caveats) and caveats[-1].endswith("322,936.88.")


def test_a_finding_on_a_won_deals_invoice_is_inside_a_figure_of_deals():
    deals = [(20, 78000.0, 9, [20], [20], [189], [83, 108]), (21, 5000.0, 8, [], [21], [], [])]
    item = _finding(affects=["billed", "cash"], invoice_ids=[189], payment_ids=[108],
                    records=[{"kind": "invoice", "id": 189, "ref": "INV/2026/00111"}])
    e = ledger._entry(item, _figure(deal=[20, 21]), set(), deals, "deals", {"deals"}, True, True)
    assert e and e["overlap_amount"] == 78000.0 and "INV/2026/00111" in e["refs"]
