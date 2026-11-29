"""The ledger, lineage, field sweep and change history on a small invented company in a scratch Postgres.
Skipped without a Postgres to make a scratch database in, or without dbt (see tests/fixture_world.py)."""

import sys
from pathlib import Path

import pytest
from psycopg.conninfo import make_conninfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from fixture_world import World, build_world, drop_world  # noqa: E402

from analyst import domain as domains  # noqa: E402
from analyst import graph, ledger, lineage, onboard  # noqa: E402
from analyst.domain import Domain  # noqa: E402
from analyst.model import FakeModel  # noqa: E402

OCTOBER = ("select sum(amount) as billed from intermediate.int_invoices where invoice_date >= '2026-10-01' "
           "and invoice_date < '2026-11-01' and move_type = 'out_invoice'")
OWED = "select sum(open) as owed from marts.revenue_by_customer"


def _order(w, oid, deal, partner, amount, invoices, when):
    """One saved version of a confirmed sales order."""
    w.add("sale_order", oid, {"name": f"S{oid:05d}", "partner_id": [partner, "x"], "opportunity_id": [deal, "d"],
                              "state": "sale", "date_order": "2026-09-20 00:00:00", "amount_total": amount,
                              "currency_id": [1, "USD"], "invoice_ids": list(invoices)}, when)


def _deal(w, did, partner, name, stage, when):
    """One saved version of a CRM opportunity in a stage."""
    w.add("crm_lead", did, {"name": name, "type": "opportunity", "partner_id": [partner, "x"],
                            "stage_id": [stage, "Won" if stage == 1 else "Proposition"], "expected_revenue": 4000.0,
                            "date_closed": "2026-08-01 00:00:00", "active": True,
                            "create_date": "2026-07-01 00:00:00"}, when)


def build() -> World:
    w = World()
    w.partner(1, "Acme Ltd")
    w.partner(2, "Beta Supply")
    w.partner(3, "Gamma Works", active=False)
    for p in range(4, 14):
        w.partner(p, f"Filler {p} Co")
    w.add("crm_stage", 1, {"name": "Won", "is_won": True, "sequence": 4})
    w.add("crm_stage", 2, {"name": "Proposition", "is_won": False, "sequence": 3})
    w.invoice(101, "INV/2026/00101", 1, "2026-10-05", "2026-11-05", 1000, 1000)
    w.invoice(102, "INV/2026/00102", 2, "2026-10-10", "2026-11-10", 2000, 0)
    w.payment(3001, 2, 2000, "2026-10-15", [102])
    w.invoice(103, "INV/2026/00103", 3, "2026-09-10", "2026-10-10", 500, 500)
    _deal(w, 5, 1, "Acme fit-out", 1, "2026-08-01 09:00:00")
    _order(w, 10, 5, 1, 1000, [101], "2026-09-20 09:00:00")
    _order(w, 10, 5, 1, 1500, [101], "2026-10-20 09:00:00")   # raised after its invoice
    _deal(w, 6, 3, "Gamma refit", 1, "2026-08-01 09:00:00")
    _deal(w, 6, 3, "Gamma refit", 2, "2026-09-01 09:00:00")   # left a won stage
    return w


FINDINGS = [
    {"refs": ["INV/2026/00101", "S00010"], "customer": "Acme Ltd", "affects": ["billed", "open"], "amount": 500,
     "detail": "S00010 was raised to 1,500 after INV/2026/00101 billed 1,000.",
     "what_happened": "INV/2026/00101 billed 1,000 on 2026-10-05; S00010 went from 1,000 to 1,500 on 2026-10-20",
     "means": "Billed is right as booked; 500 of the order is not billed"},
    {"refs": ["INV/2026/00103"], "customer": "Gamma Works", "affects": ["billed"], "amount": 500,
     "detail": "INV/2026/00103 is billed to an archived customer."},
    {"refs": ["INV/2026/00102"], "customer": "Beta Supply", "affects": ["open"], "amount": 2000,
     "detail": "INV/2026/00102 was settled by a payment from Beta Supply."},
]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    conn = build_world(build(), tmp_path_factory.mktemp("ledger"))
    if conn is None:
        pytest.skip("no Postgres or dbt for a scratch world")
    onboard._store(conn, [onboard.valid(f, onboard._known(conn)) | {"check_sql": "select 1"} for f in FINDINGS],
                   onboard._known(conn))
    dom = Domain(name="finance", title="t", dsn=make_conninfo(**{**conn.admin_base, "dbname": conn.name}),
                 executor="clearledger", schemas=["marts", "intermediate", "staging"], as_of="2026-10-27",
                 issues="marts.data_issues", investigate=False)
    domains.read_columns(dom, conn)
    yield conn, dom
    drop_world(conn)


def _trace(conn, dom, sql):
    """The figure's records by code, with a model that must not be called."""
    return lineage.trace(dom, conn, FakeModel([]), "sys", "q", sql)


def test_the_records_behind_a_company_wide_figure_come_from_a_code_rewrite(world):
    conn, dom = world
    got = _trace(conn, dom, OCTOBER)
    assert got["lineage"] == "code"
    assert got["figure_records"]["invoice"] == [101, 102] and got["figure_records"]["order"] == [10]


def test_the_ledger_gives_each_finding_inside_the_figure_its_records_and_share(world):
    conn, dom = world
    recs = _trace(conn, dom, OCTOBER)["figure_records"]
    entries = ledger.build(conn, dom.issues, recs, {"billed"}, True)
    found = {tuple(e["refs"]): e for e in entries if e["type"] == "onboarding_finding"}
    inside = found[("INV/2026/00101", "S00010")]
    assert ledger.required(inside) and inside["overlap_amount"] == 1000.0 and inside["overlap_count"] == 1
    assert "What happened: INV/2026/00101 billed 1,000 on 2026-10-05" in inside["detail"]
    assert ("INV/2026/00103",) not in found                       # September, outside the figure
    paid = found[("INV/2026/00102",)]
    assert not paid["on_measure"] and not ledger.required(paid)  # about what is open, not what was billed
    assert entries[0] is inside


def test_on_what_is_owed_a_paid_invoice_is_not_inside_the_figure(world):
    conn, dom = world
    got = _trace(conn, dom, OWED)
    assert got["lineage"] == "code" and 101 in got["figure_records"]["invoice"]
    entries = ledger.build(conn, dom.issues, got["figure_records"], {"open"}, True)
    refs = {tuple(e["refs"]): e for e in entries if e["type"] == "onboarding_finding"}
    assert ("INV/2026/00102",) not in refs
    assert refs[("INV/2026/00101",)]["overlap_amount"] == 1000.0   # the order is not among this figure's records
    assert refs[("INV/2026/00103",)]["overlap_amount"] == 500.0 and not refs[("INV/2026/00103",)]["on_measure"]


def test_record_changes_list_money_and_status_changed_after_commitment(world):
    conn, _ = world
    rows = conn.execute("select kind, reference, field, old_value, new_value, after_confirmed "
                        "from intermediate.int_record_changes order by kind, reference, field").fetchall()
    assert ("order", "S00010", "amount_total", "1000", "1500", True) in rows
    assert ("deal", "Gamma refit", "stage_id", "Won", "Proposition", True) in rows
    assert not [r for r in rows if r[1] == "INV/2026/00101"]


def test_a_record_changed_after_it_was_confirmed_is_an_optional_ledger_entry(world):
    conn, dom = world
    entries = ledger.build(conn, dom.issues, _trace(conn, dom, OCTOBER)["figure_records"], {"billed"}, True)
    changed = [e for e in entries if e["type"] == "changed_after_confirmed"]
    assert [e["refs"] for e in changed] == [["S00010"]] and not ledger.required(changed[0])
    assert "amount_total 1000 -> 1500" in changed[0]["detail"]


def test_the_field_sweep_finds_an_archived_customer_that_still_owes(world):
    conn, _ = world
    sweep = onboard.field_sweep(conn, say=lambda *_: None)
    rows = [r for r in sweep.get("customers", []) if "is_active is false" in r]
    assert rows and '"record":"Gamma Works"' in rows[0] and '"open_usd":500.0' in rows[0]
    assert not [r for r in sweep.get("customers", []) if "Acme" in r]


def test_the_review_adds_a_verified_finding_the_reviewer_left_out(world, monkeypatch):
    conn, dom = world
    model = FakeModel([{"decision": "query", "sql": OCTOBER, "reason": "r"},
                       {"status": "answer", "answer": 3000.0, "explanation": "Billed in October."},
                       {"caveats": ["Beta Supply paid its invoice in full."], "answer": ""}])
    out = graph.ask(graph.build(dom, model, context=False, with_review=True, max_lookups=0),
                    "How much did we bill in October?", "w1")
    assert out["answer"] == 3000.0 and out["lineage"] == "code"
    added = [e for e in out["ledger"] if e["covered_by"] == "code"]
    assert [e["refs"] for e in added] == [["INV/2026/00101", "S00010"]]
    assert out["caveats"][0] == "Beta Supply paid its invoice in full."
    assert out["caveats"][1].startswith("INV/2026/00101, S00010 (1,000.00 of this figure): S00010 was raised")
    assert "MUST DISCLOSE" in model.prompts[2] and "1,000.00 of it" in model.prompts[2]
    assert "INV/2026/00101, S00010 (1,000.00" in out["explanation"]


def test_a_query_that_leaves_out_a_record_a_finding_names_is_sent_back_once(world):
    conn, dom = world
    cut = OCTOBER + " and invoice_ref <> 'INV/2026/00101'"
    model = FakeModel([{"decision": "query", "sql": cut, "reason": "leave out the odd one"},
                       {"decision": "query", "sql": OCTOBER, "reason": "as booked"},
                       {"status": "answer", "answer": 3000.0, "explanation": "Billed in October."},
                       {"caveats": ["INV/2026/00101 was raised on its order after billing."], "answer": ""}])
    out = graph.ask(graph.build(dom, model, context=False, with_review=True, max_lookups=0),
                    "How much did we bill in October?", "w2")
    assert "NOT RUN. The books figure must include INV/2026/00101" in model.prompts[1]
    assert out["answer"] == 3000.0 and out["attempts"][0].get("books")
    assert [e["covered_by"] for e in out["ledger"] if ledger.required(e)] == ["reviewer"]
