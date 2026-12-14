"""A domain: one warehouse the agent can answer questions about, described by a YAML file.

The file names the database, the readable schemas, how queries run and the knowledge the schema cannot
carry (what tables mean, business terms, examples, any privacy rule). Column names and types are read
live from the database.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
import yaml

from clearledger.currency import home_currency, localize

DOMAINS = Path(__file__).parent / "domains"


@dataclass
class Domain:
    name: str
    title: str
    dsn: str
    executor: str
    schemas: list[str]
    as_of: str | None
    tables: dict = field(default_factory=dict)
    terms: dict = field(default_factory=dict)
    examples: list = field(default_factory=list)
    privacy: dict | None = None
    reader_role: str | None = None
    citations: str | None = None
    not_loaded: list = field(default_factory=list)   # what the warehouse does not hold at all
    identifiers: dict = field(default_factory=dict)  # column -> words that ask for it
    issues: str | None = None  # table listing suspect records, read by the review step
    columns: dict = field(default_factory=dict)  # "schema.table" -> [(column, type)], read live
    findings: list = field(default_factory=list)  # what the onboarding pass wrote about these books, read live
    rules: list = field(default_factory=list)  # how to answer, always shown to the model (not retrieved)
    review_model: str | None = None  # a stronger model for the review step, when the domain names one
    investigate: bool = False  # the reviewer may run its own read-only checks of the books
    entities: list = field(default_factory=list)  # "schema.table.column" holding the names a question can name
    currency: str = "USD"  # the currency the books are kept in, read live

    def connect(self):
        return psycopg.connect(self.dsn, autocommit=True)


def load(name_or_path: str) -> Domain:
    path = Path(name_or_path)
    if not path.suffix:
        path = DOMAINS / f"{name_or_path}.yaml"
    d = yaml.safe_load(path.read_text())
    return Domain(
        name=d["name"], title=d["title"],
        dsn=os.environ.get(d["dsn_env"], d["dsn_default"]),
        executor=d["executor"], schemas=list(d["schemas"]), as_of=d.get("as_of"),
        tables=d.get("tables") or {}, terms=d.get("terms") or {}, examples=d.get("examples") or [],
        privacy=d.get("privacy"), reader_role=os.environ.get(d.get("reader_role_env", ""), d.get("reader_role")), citations=d.get("citations"),
        not_loaded=d.get("not_loaded") or [], identifiers=d.get("identifiers") or {},
        issues=d.get("issues"), rules=d.get("rules") or [], review_model=d.get("review_model"),
        investigate=bool(d.get("investigate")), entities=d.get("entities") or [],
    )


def read_columns(dom: Domain, conn) -> dict:
    """Every table and column the agent may read, with types, from the live catalog."""
    with conn.cursor() as cur:
        cur.execute("""
            select table_schema || '.' || table_name, column_name, data_type
            from information_schema.columns
            where table_schema = any(%s)
            order by table_schema, table_name, ordinal_position""", (dom.schemas,))
        cols: dict = {}
        for table, column, kind in cur.fetchall():
            cols.setdefault(table, []).append((column, kind))
    dom.columns = cols
    # The onboarding pass's notes on these books (analyst/onboard.py), when it has run here.
    with conn.cursor() as cur:
        cur.execute("select to_regclass('marts.onboarding_findings')")
        if cur.fetchone()[0]:
            cur.execute("select entity_ref, detail from marts.onboarding_findings order by issue_id")
            dom.findings = [{"refs": r, "detail": d} for r, d in cur.fetchall()]
    set_currency(dom, home_currency(conn))
    return cols


def home_rule(code: str) -> str:
    """What the model must know about books kept in a currency other than US dollars."""
    return (f"These books are kept in {code}: every amount column named amount, invoiced, paid, open, ordered, "
            f"cash_received or expected_revenue is in {code}, and a figure is given in {code} unless the question "
            f"asks for another currency. A customer billed in USD counts as from the United States when its "
            f"country is empty, just as one billed in another country's currency counts as from that country.")


def set_currency(dom: Domain, code: str) -> None:
    """Point the domain's texts at the currency the books are kept in (once; USD changes nothing)."""
    if code == dom.currency:
        return
    dom.currency = code
    dom.tables = _swap(dom.tables, code)
    dom.terms = _swap(dom.terms, code)
    dom.examples = _swap(dom.examples, code)
    dom.not_loaded = _swap(dom.not_loaded, code)
    dom.rules = _swap(dom.rules, code) + [home_rule(code)]


def _swap(value, code: str):
    if isinstance(value, str):
        return localize(value, code)
    if isinstance(value, dict):
        return {k: _swap(v, code) for k, v in value.items()}
    if isinstance(value, list):
        return [_swap(v, code) for v in value]
    return value


def bare_schema(dom: Domain) -> str:
    """Table and column names with types only: what a plain text-to-SQL prompt gets."""
    return "\n".join(f"{t}({', '.join(f'{c} {k}' for c, k in cols)})" for t, cols in dom.columns.items())


def documents(dom: Domain) -> list[dict]:
    """The retrievable pieces of domain knowledge: one per table, term and example."""
    docs = []
    for table, cols in dom.columns.items():
        info = dom.tables.get(table) or {}
        notes = info.get("columns") or {}
        lines = [f"TABLE {table}: {info.get('about', '(no description)')}"]
        if info.get("notes"):
            lines.append(f"  Note: {info['notes']}")
        for c, k in cols:
            lines.append(f"  - {c} {k}" + (f": {notes[c]}" if c in notes else ""))
        docs.append({"kind": "table", "key": table, "text": "\n".join(lines)})
    for term, meaning in dom.terms.items():
        docs.append({"kind": "term", "key": term, "text": f"TERM {term}: {meaning}"})
    for i, f in enumerate(dom.findings):
        docs.append({"kind": "finding", "key": f"finding-{i}",
                     "text": f"NOTED ON FIRST READ OF THESE BOOKS ({f['refs']}): {f['detail']}"})
    for i, ex in enumerate(dom.examples):
        docs.append({"kind": "example", "key": f"example-{i}",
                     "text": f"EXAMPLE\n  Question: {ex['question']}\n  SQL: {ex['sql']}"})
    return docs
