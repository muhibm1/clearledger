"""The plain comparison arm checks its draft once before answering, and keeps every caveat."""

from analyst.eval import plain
from analyst.model import FakeModel


class _Books:
    """Books that answer every lookup with one row."""

    about = "Each lookup is one SQL SELECT."

    def __init__(self):
        self.ran = []

    def run(self, lookup):
        self.ran.append(lookup)
        return {"ok": True, "rows": [{"n": 1}]}


def test_the_draft_is_checked_once_and_caveats_are_joined_without_a_limit():
    books = _Books()
    long = "INV/2026/00089 is a deposit owed back. " * 30
    model = FakeModel([
        {"action": "lookup", "lookup": "select 1"},
        {"action": "final", "status": "answer", "answer": "100", "explanation": "Billed 100.", "caveats": []},
        {"action": "lookup", "lookup": "select 2"},
        {"action": "final", "status": "answer", "answer": "100", "explanation": "Billed 100.",
         "caveats": [long, "S00010 was raised after its invoice."]},
    ])
    out = plain.answer(lambda: books, model, "What did we bill?")
    assert books.ran == ["select 1", "select 2"]
    assert "SELF-CHECK" in model.prompts[2] and '"answer": "100"' in model.prompts[2]
    assert out["answer"] == "100" and out["caveats"][1] == "S00010 was raised after its invoice."
    assert out["explanation"] == "Billed 100. " + long + " S00010 was raised after its invoice."
    assert out["steps"][1]["after_draft"] and "700" not in plain.RULES


def test_the_warehouse_arm_never_reads_the_analysts_onboarding_findings():
    assert plain.hidden("select * from marts.onboarding_findings")
    assert plain.hidden('select detail from "marts"."onboarding_findings" where 1 = 1')
    assert plain.hidden("SELECT * FROM MARTS.ONBOARDING_FINDINGS")
    assert not plain.hidden("select * from marts.data_issues")
    wh = plain.Warehouse.__new__(plain.Warehouse)
    wh.ask = type("A", (), {"query": staticmethod(lambda conn, q: {"ok": True, "rows": []})})
    wh.conn = None
    assert wh.run("select * from marts.onboarding_findings") == {"ok": False, "error": "that table is not available"}
    assert wh.run("select 1")["ok"]


def test_the_lookup_limit_is_twelve_and_the_self_check_still_comes():
    books = _Books()
    model = FakeModel([{"action": "lookup", "lookup": f"select {i}"} for i in range(13)]
                      + [{"action": "final", "status": "answer", "answer": "1", "explanation": "x"}])
    out = plain.answer(lambda: books, model, "q")
    assert len(books.ran) == 12 and out["status"] == "answer"
    assert "No lookups left" in model.prompts[-1] and "SELF-CHECK" in model.prompts[-1]
