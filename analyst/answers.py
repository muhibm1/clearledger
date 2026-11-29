"""Rules about the shape of an answer that code can check, so the model need not remember them.

- A ranking question ("which customer has the most...") must not be answered with a query that cuts
  at LIMIT: rows tied at the cut-off vanish and the answer names one winner of several.
- A question that asks for an identifier ("and on which invoice?", "who was it to?") is not answered
  by the amount alone: the identifier in the rows must appear in the answer. Which questions ask for
  which identifier is the domain's knowledge (its `identifiers`), not this module's.
"""

import re

SUPERLATIVE = re.compile(
    r"\b(most|least|fewest|largest|smallest|biggest|highest|lowest|greatest|top|bottom|oldest|newest|"
    r"latest|earliest|longest|shortest|best|worst)\b", re.IGNORECASE)
ASKS_FOR_ONE = re.compile(r"\b(which|who|whom|whose|what|name)\b", re.IGNORECASE)
TIE_SAFE = re.compile(r"(?i)\b(rank|dense_rank|with\s+ties)\b|\bmax\s*\(|\bmin\s*\(")
LIMIT = re.compile(r"(?i)\blimit\s+(\d+)\b|\bfetch\s+first\s+(\d+)\b")


def ranking_advice(question: str, sql: str) -> str | None:
    """Why a query that cuts a ranking at LIMIT is not run yet, or None when it is fine."""
    if not (SUPERLATIVE.search(question) and ASKS_FOR_ONE.search(question)):
        return None
    cut = LIMIT.search(sql)
    if not cut or TIE_SAFE.search(sql):
        return None
    return ("This is a ranking question and LIMIT can hide ties: if two rows share the top value, one of "
            "them is silently dropped. Rewrite it so every row tied at the cut-off is returned (for example "
            "rank() over (order by the measure desc) <= N, or the measure = the maximum), and select the "
            "measure so the answer can state a tie.")


RECORD_COLUMN = re.compile(r"(?i)^(\w*_name|name|\w*_ref|reference|customer_key|partner_id|invoice_id|payment_id|"
                           r"order_id|deal_id)$")
ID_KIND = {"invoice_id": "invoice", "payment_id": "payment", "order_id": "order", "deal_id": "deal",
           "customer_key": "customer"}
ASKS_TO_EXCLUDE = re.compile(r"(?i)\b(exclud\w*|without|except\w*|other than|not counting|leav\w* out|ignor\w*|"
                             r"apart from|aside from|besides|net of)\b")


def negative_filters(sql: str) -> list[tuple[str, object]]:
    """(column, value) for every filter that leaves out a named record: `<>`, `!=`, `not in`, `not like`,
    `not ilike` or `is distinct from` on a name, reference or id column against a literal."""
    import sqlglot
    from sqlglot import exp

    try:
        tree = sqlglot.parse_one(sql or "", read="postgres")
    except Exception:  # noqa: BLE001 - an unreadable query is checked elsewhere
        return []
    if tree is None:
        return []
    out = []
    for node in tree.find_all(exp.NEQ, exp.NullSafeNEQ, exp.Not):
        cmp = node.this if isinstance(node, exp.Not) else node
        if isinstance(cmp, exp.Paren):
            cmp = cmp.this
        if isinstance(node, exp.Not) and not isinstance(cmp, (exp.In, exp.Like, exp.ILike)):
            continue
        sides = [cmp.this] + ([cmp.expression] if cmp.args.get("expression") is not None else [])
        column = next((s for s in sides if isinstance(s, exp.Column)), None)
        if column is None or not RECORD_COLUMN.match(column.name):
            continue
        values = cmp.expressions if isinstance(cmp, exp.In) else [s for s in sides if s is not column]
        for v in values:
            if isinstance(v, exp.Literal):
                out.append((column.name.lower(), int(v.this) if not v.is_string and v.this.isdigit()
                            else v.this.strip("%").strip()))
    return out


def excluded_records(question: str, filters: list[tuple[str, object]], known: dict) -> list[str]:
    """The filtered-out values that a verified finding names, unless the question itself names the record
    or asks to leave something out. `known` is ledger.finding_names()."""
    if not filters or ASKS_TO_EXCLUDE.search(question or ""):
        return []
    asked = (question or "").lower()
    hits = []
    for col, value in filters:
        if isinstance(value, int):
            kind = ID_KIND.get(col)
            if kind and value in (known.get("ids") or {}).get(kind, ()) and not re.search(rf"\b{value}\b", asked):
                hits.append(f"{col} {value}")
            continue
        v = str(value).lower()
        if len(v) < 3 or v in asked:
            continue
        if any(v == r or v in r or (len(r) >= 5 and r in v) for r in known.get("refs") or ()):
            hits.append(str(value))
    return list(dict.fromkeys(hits))


def books_advice(hits: list[str]) -> str:
    """Why a query that filters out records a finding names is not run."""
    return (f"The books figure must include {', '.join(hits)}: a note or finding says something is wrong "
            "there, but the figure is what the books record. Remove that exclusion and report it as booked; "
            "the problem is stated beside the figure, with the figure without it.")


def missing_identifiers(identifiers: dict, question: str, rows: list[dict], answer) -> dict:
    """Identifier columns the question asks for whose values are in the rows but not in the answer.

    `identifiers` maps a column name to regular expressions that mark a question as asking for it
    ({"invoice_ref": ["\\b(which|what)\\b[^?.]*\\binvoice\\b"]}). Only small results are checked: a
    long list is its own answer."""
    if not identifiers or not rows or len(rows) > 5:
        return {}
    shown = str(answer).lower()
    out = {}
    for col, patterns in identifiers.items():
        if col not in rows[0] or not any(re.search(p, question, re.IGNORECASE) for p in patterns):
            continue
        values = [str(r[col]) for r in rows if r.get(col) not in (None, "")]
        lacking = [v for v in dict.fromkeys(values) if v.lower() not in shown]
        if lacking:
            out[col] = lacking
    return out


def with_identifiers(answer, missing: dict):
    """The answer with the missing identifiers added, as a list of strings."""
    parts = [] if answer is None else (list(answer) if isinstance(answer, list) else [answer])
    return [str(p) for p in parts] + [v for vals in missing.values() for v in vals]
