"""Two comparison runs for a blind company: the model the review step uses, with none of the analyst.

Both arms get the question, an instruction to name what is wrong behind a figure and to decline what the
records cannot answer, a loop of up to 12 read-only lookups, one self-check of its draft against the
records before the final answer, and no limit on its caveats; neither gets the onboarding pass, review
step, retrieval notes or domain file. `warehouse` has the model write SQL against the built warehouse
(table and column names of every schema the analyst reads, the change history included), measuring what
the analyst adds to the warehouse. `odoo` has it read Odoo through
`search_read` and `read_group`, limited to what the platform loads (`clearledger/sources.py`), measuring
what the whole platform adds. Output has the analyst run's shape, so the same grader scores all three.

  python -m analyst.eval.plain warehouse|odoo <questions.jsonl> <out.json> [--model opus] [--limit N]
"""

import argparse
import concurrent.futures as cf
import json
import os
import re
from pathlib import Path

from analyst.model import CommandLineModel, ModelError
from clearledger.sources import DOMAINS, SOURCES

AS_OF = "2026-10-27"
MAX_LOOKUPS = 12
ROWS_SHOWN = 80
CELL_CHARS = 6000

RULES = f"""You are a careful finance analyst answering one question about a company's books. Today is {AS_OF}.
Report money in US dollars unless the question asks otherwise.
Work in steps. In each step either run one read-only lookup or give the final answer. You may run at most
{MAX_LOOKUPS} lookups.
A good answer does three things:
1. It gives the figure the books show, computed from the records, not estimated.
2. It checks the records behind the figure, and if something in them makes the figure misleading or wrong
   (an error, a duplicate, a contradiction, an odd reference or note, anything a careful analyst would
   flag), it says so plainly and names the records.
3. If the records you can reach do not hold what the question needs, it says the question cannot be
   answered from these records and gives no made-up figure.
Final answers: status "answer" with the answer, or status "not_answerable" when the records cannot answer.
Put the books figure first, then each caveat naming its records.
Before your answer is taken, you will be asked once to check it against the records."""

SELF_CHECK = ("SELF-CHECK. Your draft final answer is below. Re-read it against the records; run further lookups "
              "if anything in it is unverified, then give the final answer.\nDRAFT: ")

STEP = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["lookup", "final"]},
        "lookup": {"type": "string", "description": "The lookup to run, when action is lookup."},
        "status": {"type": "string", "enum": ["answer", "not_answerable"]},
        "answer": {"type": "string", "description": "The final answer, when action is final."},
        "explanation": {"type": "string"},
        "caveats": {"type": "array", "items": {"type": "string"},
                    "description": "When action is final: each problem behind the figure, naming its records."},
    },
    "required": ["action"],
}


def _clip(value) -> str:
    text = json.dumps(value, default=str)
    return text if len(text) <= CELL_CHARS else text[:CELL_CHARS] + " ...(cut)"


def rules_for(code: str) -> str:
    """The rules, for books kept in the given currency (the same currency note the analyst gets)."""
    if code == "USD":
        return RULES
    from analyst.domain import home_rule
    from clearledger.currency import localize

    return localize(RULES, code) + "\n" + home_rule(code)


class Warehouse:
    """Read-only SQL over the built warehouse, table and column names only."""

    def __init__(self):
        import psycopg

        from clearledger import ask

        self.ask = ask
        self.conn = psycopg.connect(os.environ["CLEARLEDGER_DSN"], autocommit=True)
        ask.ensure_reader(self.conn)
        rows = self.conn.execute(
            "select table_schema, table_name, string_agg(column_name || ' ' || data_type, ', ' order by ordinal_position)"
            " from information_schema.columns where table_schema in ('marts','intermediate','staging')"
            " group by 1, 2 order by 1, 2").fetchall()
        from clearledger.currency import home_currency

        self.currency = home_currency(self.conn)
        self.about = ("Each lookup is one PostgreSQL SELECT statement. Tables:\n"
                      + "\n".join(f"{s}.{t}({cols})" for s, t, cols in rows if f"{s}.{t}" not in HIDDEN))

    def run(self, lookup: str):
        if hidden(lookup):
            return {"ok": False, "error": "that table is not available"}
        return self.ask.query(self.conn, lookup)


# The analyst's own first read of the books: this arm runs without it.
HIDDEN = {"marts.onboarding_findings"}


def hidden(lookup: str) -> bool:
    """Whether a lookup names a table this arm may not read."""
    text = (lookup or "").lower().replace('"', "")
    return any(re.search(rf"\b{re.escape(t.split('.')[1])}\b", text) for t in HIDDEN)


class OdooBooks:
    """Read-only calls on Odoo, limited to the models and fields the platform loads."""

    def __init__(self):
        from clearledger.odoo import Odoo

        self.odoo = Odoo(os.environ["ODOO_URL"], os.environ["ODOO_DB"], os.environ.get("ODOO_USER", "admin"),
                         os.environ.get("ODOO_PASSWORD", "admin"))
        listing = "\n".join(f"{m}: id, {', '.join(f)}" for m, f in SOURCES.items())
        self.about = (
            "Each lookup is one JSON object calling Odoo 17, one of:\n"
            '{"method": "search_read", "model": "<model>", "domain": [...], "fields": [...], "limit": 80, "order": "id"}\n'
            '{"method": "read_group", "model": "<model>", "domain": [...], "fields": ["amount_total_signed:sum"], "groupby": ["partner_id"]}\n'
            '{"method": "search_count", "model": "<model>", "domain": [...]}\n'
            "Only these models and fields exist for you:\n" + listing
            + "\nOn account.move only customer invoices and credit notes (move_type out_invoice, out_refund) are in scope;"
              " on account.payment only customer payments.")

    def run(self, lookup: str):
        try:
            call = json.loads(lookup)
        except json.JSONDecodeError as exc:
            return {"error": f"the lookup is not JSON: {exc}"}
        model, method = call.get("model"), call.get("method")
        if model not in SOURCES or method not in ("search_read", "read_group", "search_count"):
            return {"error": "only search_read, read_group and search_count on the listed models are allowed"}
        allowed = set(SOURCES[model]) | {"id"}
        domain = list(call.get("domain") or [])
        used = {str(t[0]).split(".")[0].split(":")[0] for t in domain if isinstance(t, (list, tuple))}
        used |= {str(f).split(":")[0] for f in call.get("fields") or []}
        used |= {str(g).split(":")[0] for g in call.get("groupby") or []}
        if used - allowed:
            return {"error": f"fields not loaded: {sorted(used - allowed)}"}
        domain = domain + [list(t) for t in DOMAINS.get(model, [])]
        try:
            if method == "search_count":
                return {"count": self.odoo.execute(model, "search_count", domain)}
            if method == "read_group":
                rows = self.odoo.execute(model, "read_group", domain, call.get("fields") or [],
                                         call.get("groupby") or [], lazy=False)
                return {"rows": rows[:ROWS_SHOWN], "total_rows": len(rows)}
            rows = self.odoo.execute(model, "search_read", domain, call.get("fields") or sorted(allowed),
                                     limit=min(int(call.get("limit") or ROWS_SHOWN), 200),
                                     order=call.get("order") or "id")
            return {"rows": rows, "total_rows": self.odoo.execute(model, "search_count", domain)}
        except Exception as exc:  # a bad domain or field: the model sees the error and can retry
            return {"error": str(exc)[:400]}


def _final(out: dict, steps: list, draft: dict | None) -> dict:
    """A final reply in the analyst run's shape: caveats joined into the explanation."""
    caveats = [c for c in out.get("caveats") or [] if isinstance(c, str) and c.strip()]
    explanation = " ".join(x for x in [out.get("explanation") or ""] + caveats if x)
    return {"status": out.get("status") or "answer", "answer": out.get("answer"), "explanation": explanation,
            "caveats": caveats, "draft": draft, "steps": steps}


def answer(make_books, model, question: str) -> dict:
    """One question: lookups until a draft answer, one self-check against the records (more lookups
    allowed within the same limit), then the final answer."""
    books = make_books()
    system = rules_for(getattr(books, "currency", "USD")) + "\n\n" + books.about
    log, steps = [], []
    draft = None
    used = 0
    for _ in range(MAX_LOOKUPS + 2):
        left = MAX_LOOKUPS - used
        prompt = (f"Question: {question}\n\n" + "".join(log)
                  + (f"\n{SELF_CHECK}{json.dumps(draft, default=str)}\n" if draft else "")
                  + (f"\nLookups left: {left}." if left else "\nNo lookups left: give the final answer now."))
        try:
            out = model(system, prompt, STEP)
        except ModelError as exc:
            return {"status": "failed", "answer": None, "explanation": str(exc), "steps": steps}
        if out.get("action") == "final" or not left:
            if draft is None:
                draft = {k: out.get(k) for k in ("status", "answer", "explanation", "caveats")}
                continue
            return _final(out, steps, draft)
        lookup = out.get("lookup") or ""
        result = books.run(lookup)
        steps.append({"lookup": lookup, "error": result.get("error") if isinstance(result, dict) else None,
                      "after_draft": draft is not None})
        used += 1
        log.append(f"Lookup {used}: {lookup}\nResult: {_clip(result)}\n")
    return _final(draft, steps, draft) if draft else {"status": "failed", "answer": None,
                                                      "explanation": "no final answer", "steps": steps}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("arm", choices=["warehouse", "odoo"])
    p.add_argument("questions")
    p.add_argument("out")
    p.add_argument("--model", default="opus")
    p.add_argument("--limit", type=int)
    a = p.parse_args()
    out = Path(a.out)
    rows = [json.loads(line) for line in open(a.questions)][: a.limit]
    model = CommandLineModel(a.model, usage_log=out.with_suffix(".usage.jsonl"))
    make_books = Warehouse if a.arm == "warehouse" else OdooBooks

    def one(row: dict) -> dict:
        return {"id": row["id"], "question": row["question"], **answer(make_books, model, row["question"])}

    with cf.ThreadPoolExecutor(4) as pool:
        records = list(pool.map(one, rows))
    out.write_text(json.dumps({"model": a.model, "condition": f"plain-{a.arm}", "records": records},
                              indent=1, default=str))
    print("wrote", out, len(records))


if __name__ == "__main__":
    main()
