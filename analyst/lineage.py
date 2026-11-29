"""The records behind a figure: the exact invoices, payments, orders, deals and customers an answer's
query computed it from, so a caveat can be tied to the figure by record id, not by wording.

Code first rewrites a simple query (one SELECT over tables that expose id columns) to list those ids;
otherwise the drafting model writes one `records_sql`, repaired once on error. Either runs through the
same read-only path as any query, with a higher row cap. When neither gives usable ids the review falls
back to the records the answer's rows, filters and question name.
"""

import sqlglot
from sqlglot import exp

from . import sql as sqltool

ROWS = 5000
ID_COLUMNS = {"invoice_id": "invoice", "payment_id": "payment", "order_id": "order", "deal_id": "deal",
              "customer_key": "customer"}
# Arrays on a mart row that hold the records the row is built from.
SOURCE_ARRAYS = {"source_invoice_ids": "invoice", "source_payment_ids": "payment", "source_order_ids": "order"}
NAME_OF = {kind: col for col, kind in ID_COLUMNS.items()}

LINEAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "records_sql": {"type": "string",
                        "description": "One PostgreSQL SELECT returning one row per record the figure is computed "
                                       "from, with the id columns that apply."},
    },
    "required": ["records_sql"],
}
RULES = (
    "Write one SELECT that lists the records the figure above is computed from: the same tables, joins and "
    "filters as the query, with aggregation, GROUP BY, ORDER BY and LIMIT removed, one row per "
    "underlying record. Select whichever of these columns apply, named exactly so: invoice_id, payment_id, "
    "order_id, deal_id, customer_key. When a table holds a record list as an array (source_invoice_ids, "
    "source_payment_ids, source_order_ids), unnest it as invoice_id, payment_id or order_id. Keep every "
    "filter that decides which records count. If a HAVING or a ranking picks groups, keep that choice "
    "with a subquery. Name every table with its schema."
)


def rewrite(sql: str, columns: dict) -> str | None:
    """The query rewritten by code to list its records' ids, or None when its shape is not a simple one:
    one SELECT, no CTE, HAVING, window or set operation, over tables whose id columns are known."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001 - an unreadable query goes to the model
        return None
    # A HAVING, a LIMIT or a window picks some groups or rows over others: the model keeps that choice.
    if not isinstance(tree, exp.Select) or tree.args.get("with") or tree.args.get("having") \
            or tree.args.get("limit") or tree.find(exp.Window):
        return None
    source = tree.args.get("from")
    joins = tree.args.get("joins") or []
    tables = [source.this if source else None] + [j.this for j in joins]
    if not all(isinstance(t, exp.Table) and t.db for t in tables):
        return None
    picks, kinds = [], set()
    for t in tables:
        have = {c.lower() for c, _ in columns.get(f"{t.db}.{t.name}".lower(), [])}
        alias = t.alias_or_name
        for col, kind in ID_COLUMNS.items():
            if col in have and kind not in kinds:
                picks.append(f'"{alias}".{col} as {col}')
                kinds.add(kind)
        for col, kind in SOURCE_ARRAYS.items():
            if col in have and kind not in kinds and not joins:  # a joined row repeats its arrays
                picks.append(f'unnest("{alias}".{col}) as {NAME_OF[kind]}')
                kinds.add(kind)
    if not picks:
        return None
    out = tree.copy()
    for key in ("group", "order", "limit", "offset", "distinct", "having"):
        out.set(key, None)
    out.set("expressions", sqlglot.parse_one("select " + ", ".join(picks), read="postgres").expressions)
    return out.sql(dialect="postgres")


def collect(rows: list[dict]) -> dict | None:
    """Ids by kind from a records query's rows, or None when the rows carry no id column or a value
    that is not an integer id."""
    if not rows:
        return {}
    cols = [c for c in rows[0] if c in ID_COLUMNS]
    if not cols:
        return None
    out: dict[str, set] = {}
    for r in rows:
        for c in cols:
            v = r.get(c)
            if v is None:
                continue
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            if not isinstance(v, int) or isinstance(v, bool):
                return None
            out.setdefault(ID_COLUMNS[c], set()).add(v)
    return {k: sorted(v) for k, v in out.items()}


def _prompt(question: str, sql: str, columns: dict, tables: list[str], error: str = "", tried: str = "") -> str:
    """The model's prompt for a records query."""
    shown = "\n".join(f"{t}({', '.join(c for c, _ in columns.get(t, []))})" for t in tables)
    return (f"QUESTION\n{question}\n\nQUERY THAT COMPUTED THE FIGURE\n{sql}\n\nTABLES IT READS\n{shown}\n\n"
            + (f"YOUR LAST TRY\n{tried}\nFAILED: {error}\n\n" if error else "") + RULES)


def trace(dom, conn, model, system: str, question: str, sql: str) -> dict:
    """The figure's records: {figure_records: {kind: ids}, lineage: code | model | fallback, lineage_sql}."""
    ok, _, tables = sqltool.check(sql, dom.schemas)
    fallback = {"figure_records": {}, "lineage": "fallback", "lineage_sql": ""}
    if not ok or not tables:
        return fallback
    sqltool.prepare(dom, conn)
    coded = rewrite(sql, dom.columns)
    if coded:
        got = sqltool.run(dom, conn, coded, max_rows=ROWS)
        ids = collect(got["rows"]) if got["ok"] else None
        if ids is not None:
            return {"figure_records": ids, "lineage": "code", "lineage_sql": coded}
    error, tried = "", ""
    for _ in range(2):
        try:
            out = model(system, _prompt(question, sql, dom.columns, tables, error, tried), LINEAGE_SCHEMA)
        except Exception:  # noqa: BLE001 - a failed call falls back, it never loses the answer
            return fallback
        tried = (out.get("records_sql") or "").strip()
        if not tried:
            return fallback
        got = sqltool.run(dom, conn, tried, max_rows=ROWS)
        if not got["ok"]:
            error = str(got["error"])[:300]
            continue
        ids = collect(got["rows"])
        if ids is not None:
            return {"figure_records": ids, "lineage": "model", "lineage_sql": tried}
        error = "the rows carry no integer id column named invoice_id, payment_id, order_id, deal_id or customer_key"
    return fallback
