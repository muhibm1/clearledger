"""The review step: before an answer goes out, check the books behind it for anything that makes the
figure misleading, and say so in the answer. The figure itself is never changed here.

Code picks what the model sees, so nothing depends on its memory: the issues (from the warehouse's issues
table) that name a record the answer is built on, and for a company-wide figure every issue on the measure
the query reads. The model then writes the caveats a careful analyst would state, or none.
"""

import json
import re

MAX_ISSUES = 40
FINDINGS_TABLE = "marts.onboarding_findings"  # written by analyst/onboard.py
MAX_RECORDS = 40

ENTITY_COLUMNS = ("customer_name", "customer_key", "invoice_ref", "deal_name", "payment_ref", "order_ref",
                  "first_posted_customer", "entity_ref")
# The measure a query reads, from its column names, mapped to the issues' `affects` vocabulary.
MEASURES = [
    (r"past_due|late_|days_past|overdue|(?<!st)aging|due_date", "past_due"),  # not the 'aging' in 'staging'
    (r"\bopen\b|amount_open|total_open|owed|residual", "open"),
    (r"cash|payment|paid", "cash"),
    (r"invoiced|amount\b|billed|amount_in_invoice_currency|avg\(|average", "billed"),
    (r"deal|order(?!\s+by\b)|won|lost|stage|expected_revenue", "deals"),  # not the 'order' in 'order by'
    (r"count\(|avg\(|average", "counts"),
]
# A filter on a name or reference names an entity; a filter on a date, a state or a type does not.
NAME_FILTER = re.compile(r"(?i)\b(\w*(?:name|ref))\)?\s*(?:i?like|=|~\*?)\s*'%?([^'%]{3,})%?'")
ID_FILTER = re.compile(r"(?i)\b(customer_key|deal_id|invoice_id|partner_id|order_id|payment_id)\s*(?:=|in\s*\()\s*(\d+)")
ID_NAMES = {
    "customer_key": "select customer_name from intermediate.int_customers where customer_key = %s limit 1",
    "partner_id": "select partner_name from staging.stg_partners where partner_id = %s",
    "deal_id": "select deal_name from staging.stg_deals where deal_id = %s",
    "invoice_id": "select invoice_ref from staging.stg_invoices where invoice_id = %s",
    "order_id": "select order_ref from staging.stg_orders where order_id = %s",
    "payment_id": "select payment_ref from staging.stg_payments where payment_id = %s",
}

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "caveats": {"type": "array", "items": {"type": "string"},
                    "description": "Most material first, each one short sentence with its figures and the "
                                   "record references exactly as the books write them. Empty when nothing "
                                   "bears on the answer."},
        "answer": {"type": "string",
                   "description": "Empty, unless an issue shows the answer misstates what was asked: then the "
                                  "answer restated with the books figure AND the corrected one, for example "
                                  "'34 on the books; 33 excluding the test account'."},
    },
    "required": ["caveats", "answer"],
}

REVIEW_RULES = (
    "You are checking an answer before it goes to a finance reader. The figure is what the books say; "
    "keep it. Your job is to state what makes it misleading, if anything. Read the issues found in the "
    "books and the records below. A caveat is needed when an issue touches a record that is counted in "
    "this answer or that the question is about: a figure that includes a test account, a duplicate, a "
    "mis-converted amount, a mistyped date, a payment not posted or with no customer, a payer who is not "
    "the customer, an order on another customer's deal, a record that contradicts another, invoices for "
    "zero. When the figure covers a period or a subset, use each issue's dates and amounts to decide "
    "whether its record is inside the figure, and say how much of the figure it is. Also look at the "
    "records yourself for anything inconsistent that the issue list missed (dates out of order, amounts "
    "or rates out of line, links that point to the wrong customer, statuses that disagree, zero or "
    "negative values, references that repeat). Give the record (invoice, payment, deal or customer), the "
    "amount, and what the figure would be without the problem when that is clear. If the question asks "
    "whether to act (chase, send a reminder), say what to confirm first. Say in plain words what the "
    "problem means for the figure, not only that it exists: a deposit is owed back, so it is not revenue; "
    "a write-off closed an invoice without cash; a date edited after the fact is unreliable; a record "
    "linked only by free text is not in its order's own list; an unpaid fee inflates what is open and "
    "late. For a company-wide figure, mention every material issue inside it, largest first, and prefer "
    "a problem the records prove (tax charged twice, a pro-forma, a fee) over one that is only possible. "
    "An issue marked [verified finding] was checked against the books' own rows, so it counts as proved. "
    "Name each record exactly as the books write it (invoice, payment and order numbers, deal and customer "
    "names); 'two invoices' is not enough. Do not call a mart's own figure or status wrong unless the "
    "records or a check you ran show it. "
    "Only an issue that changes or qualifies THIS figure counts: a mistyped due date bears on what is late, "
    "not on what is owed; tax inside totals bears on billed figures only when the question is about "
    "revenue, tax or a currency. Write at most {count} caveats, together under {room} characters (a reader takes in no more), one per distinct problem that touches a record in the answer, most material first, with no restating of the figure, plain and specific, "
    "the question's own subject first. "
    "Fill 'answer' when the issues or records show the answer itself misleads, and a caveat alone would "
    "leave a wrong headline: it counts a test or internal account as a customer; names a deal won that "
    "the CRM also marks lost; credits a customer with an order or payment that is another party's; calls "
    "an invoice paid that was reversed by a credit note; counts as open pipeline a deal already sold or "
    "dead by its stage, or leaves such deals out of a win or loss count; adds deal values keyed in "
    "another currency as if they were dollars; gives one invoice when more were billed for the same job "
    "(a deposit billed on top of the order); or says there is something to bill when it is a duplicate. "
    "Then restate it: keep every figure the answer gave, say plainly which is the books figure, and give "
    "the corrected figure beside it, worked out from the records, for example '34 on the books; 33 "
    "excluding the test account' or '50,000 on the final invoice; 65,000 billed in all, 15,000 over the "
    "order'. Otherwise leave it empty. Never invent a problem: if nothing bears on the answer, return no "
    "caveats."
)


def _entities(conn, question: str, sql: str, rows: list[dict], wide: bool) -> set[str]:
    names = set()
    if not wide:
        for r in rows[:20]:
            for c in ENTITY_COLUMNS:
                v = r.get(c)
                if v not in (None, "") and not isinstance(v, (list, dict)):
                    names.add(str(v))
    for m in NAME_FILTER.finditer(sql or ""):
        names.add(m.group(2).strip())
    with conn.cursor() as cur:
        for m in ID_FILTER.finditer(sql or ""):
            try:
                cur.execute(ID_NAMES[m.group(1).lower()], (int(m.group(2)),))
                got = cur.fetchone()
                if got and got[0]:
                    names.add(str(got[0]))
            except Exception:
                pass
    for m in re.finditer(r"\b[A-Z]{2,6}/\d{4}/\d{3,6}\b|\bS\d{4,6}\b", question or ""):
        names.add(m.group(0))
    for m in re.finditer(r"'([^']{4,})'", question or ""):
        names.add(m.group(1))
    return {n for n in names if len(n) >= 3 and not re.fullmatch(r"[\d\-:./ ]+", n)}


def _measures(sql: str) -> set[str]:
    s = (sql or "").lower()
    return {m for pat, m in MEASURES if re.search(pat, s)}


PERIOD = re.compile(r"(?i)'\d{4}-\d{2}(?:-\d{2})?'|\bextract\s*\(|\bdate_trunc\s*\(|\bdate_part\s*\(|\binterval\b")


def cut_to_period(sql: str) -> bool:
    """Whether a query keeps only a stretch of time (a month, a year, a date range)."""
    return bool(PERIOD.search(sql or ""))


def _company_wide(sql: str, rows: list[dict]) -> bool:
    filtered = NAME_FILTER.search(sql or "") or ID_FILTER.search(sql or "")
    return not filtered or len(rows) > 5


# Columns in a result that name the records behind a figure, by the kind of record they name.
ID_COLUMNS = {"invoice_id": "invoice", "payment_id": "payment", "order_id": "order", "deal_id": "deal",
              "customer_key": "customer"}
REF_COLUMNS = {"invoice_ref": "invoice", "payment_ref": "payment", "order_ref": "order", "deal_name": "deal",
               "customer_name": "customer", "first_posted_customer": "customer"}
ARRAY_COLUMNS = {"source_invoice_ids": "invoice", "invoice_ids": "invoice", "source_payment_ids": "payment",
                 "possible_unlinked_invoice_ids": "invoice", "cancelled_invoice_ids": "invoice"}
KINDS = ("invoice", "payment", "order", "deal", "customer")
FINDING_ID_COLUMNS = {"invoice": "invoice_ids", "payment": "payment_ids", "order": "order_ids", "deal": "deal_ids",
                      "customer": "customer_keys"}
RESOLVE_SQL = """
    select 'invoice', invoice_id, invoice_ref from staging.stg_invoices where lower(invoice_ref) = any(%(exact)s)
    union all select 'payment', payment_id, payment_ref from staging.stg_payments where lower(payment_ref) = any(%(exact)s)
    union all select 'order', order_id, order_ref from staging.stg_orders where lower(order_ref) = any(%(exact)s)
    union all select 'deal', deal_id, deal_name from staging.stg_deals
        where lower(deal_name) = any(%(exact)s) or lower(deal_name) like any(%(loose)s)
    union all select distinct 'customer', customer_key, customer_name from intermediate.int_customers
        where lower(customer_name) = any(%(exact)s) or lower(customer_name) like any(%(loose)s)"""
# One hop from each record to the records it is built on or settled by.
EXPAND_SQL = """
    select 'order', o.order_id from staging.stg_orders o where o.deal_id = any(%(deal)s)
       or o.invoice_ids && %(invoice)s::int[] or o.order_id = any(%(order)s)
    union all select 'deal', o.deal_id from staging.stg_orders o where o.order_id = any(%(order)s) and o.deal_id is not null
    union all select 'invoice', unnest(o.invoice_ids) from staging.stg_orders o
        where o.order_id = any(%(order)s) or o.deal_id = any(%(deal)s)
    union all select 'invoice', unnest(p.invoice_ids) from staging.stg_payments p where p.payment_id = any(%(payment)s)
    union all select 'payment', p.payment_id from staging.stg_payments p where p.invoice_ids && %(invoice)s::int[]"""
REFS_SQL = """
    select invoice_ref from staging.stg_invoices where invoice_id = any(%(invoice)s)
    union all select payment_ref from staging.stg_payments where payment_id = any(%(payment)s)
    union all select order_ref from staging.stg_orders where order_id = any(%(order)s)
    union all select deal_name from staging.stg_deals where deal_id = any(%(deal)s)
    union all select customer_name from intermediate.int_customers where customer_key = any(%(customer)s)"""


def _q(conn, sql: str, params: dict) -> list[tuple]:
    """Runs one lookup; a warehouse without one of its tables gives no rows instead of failing the answer."""
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    except Exception:
        if not conn.autocommit:
            conn.rollback()
        return []


def answer_records(conn, question: str, sql: str, rows: list[dict], wide: bool) -> dict:
    """The records behind an answer's figure, as ids by kind: those its rows, filters and question name,
    plus one hop out. `refs` holds their references, lower-cased."""
    ids = {k: set() for k in KINDS}
    refs: set[str] = set()
    if not wide:
        for r in rows:
            for col, kind in ID_COLUMNS.items():
                v = r.get(col)
                if isinstance(v, int) and not isinstance(v, bool):
                    ids[kind].add(v)
            for col, kind in ARRAY_COLUMNS.items():
                for v in r.get(col) or [] if isinstance(r.get(col), list) else []:
                    if isinstance(v, int):
                        ids[kind].add(v)
            for col in REF_COLUMNS:
                v = r.get(col)
                if isinstance(v, str) and v.strip():
                    refs.add(v.strip().lower())
    names = _entities(conn, question, sql, rows, True)  # names from the question and the query's filters
    exact = sorted(refs | {n.lower() for n in names})
    loose = [f"%{n.lower()}%" for n in names if len(n) >= 4]
    if exact or loose:
        for kind, rid, _ in _q(conn, RESOLVE_SQL, {"exact": exact, "loose": loose or ["\x00"]}):
            ids[kind].add(rid)
    customer_level = set(ids["customer"])
    if any(ids[k] for k in ("invoice", "payment", "order", "deal")):
        params = {k: sorted(ids[k]) for k in KINDS}
        for kind, rid in _q(conn, EXPAND_SQL, params):
            if rid is not None:
                ids[kind].add(rid)
    params = {k: sorted(ids[k]) for k in KINDS}
    refs |= {r[0].lower() for r in _q(conn, REFS_SQL, params) if r[0]}
    return {"ids": ids, "customer_level": customer_level, "refs": refs}


def _id_overlap(issue: dict, behind: dict) -> str:
    """How an issue joins the answer's records: 'record', 'customer', or '' when it does not."""
    ids = behind["ids"]
    for kind in ("invoice", "payment", "order", "deal"):
        if set(issue.get(FINDING_ID_COLUMNS[kind]) or []) & ids[kind]:
            return "record"
    ref = str(issue.get("entity_ref") or "").lower()
    if ref and any(r in ref for r in behind["refs"] if len(r) >= 5 and not r.isdigit()) and \
            issue.get("issue_type") != "onboarding_finding":
        return "record"
    keys = set(issue.get("customer_keys") or []) | ({issue["customer_key"]} if issue.get("customer_key") is not None else set())
    if keys & (behind["customer_level"] or ids["customer"]):
        return "customer"
    return ""


def _line(i: dict) -> str:
    """One issue as a line for the reviewer; a verified finding keeps its record references verbatim."""
    if i.get("verified"):
        return (f"- [verified finding, records: {i.get('entity_ref')}; amount {float(i.get('amount') or 0):,.2f}] "
                f"{i['detail']}")
    return f"- [{i['issue_type']}] {i['detail']}"


def gather(conn, issues_table: str, question: str, sql: str, rows: list[dict]) -> dict:
    """The issues and records that bear on one answer, as text for the model.

    Onboarding findings join by the record ids behind the figure; detector rows by those records'
    references, by customer, or by a name the question or query filters on. For a company-wide figure,
    verified findings on the measure come first, largest first."""
    # A question declined before any query ran has no figure to qualify: only what it names is checked.
    wide = bool(sql) and _company_wide(sql, rows)
    names = _entities(conn, question, sql, rows, wide)
    measures = _measures(sql)
    behind = answer_records(conn, question, sql, rows, wide)
    cols_sql = "issue_type, entity_kind, entity_ref, customer_key, customer_name, event_date, amount, affects, detail"
    with conn.cursor() as cur:
        cur.execute(f"select {cols_sql} from {issues_table}")
        cols = [d.name for d in cur.description]
        issues = [dict(zip(cols, r)) for r in cur.fetchall()]
        # What the onboarding pass wrote on its first read of these books, when it has run.
        cur.execute("select to_regclass(%s)", (FINDINGS_TABLE,))
        findings = []
        if cur.fetchone()[0]:
            cur.execute(f"select * from {FINDINGS_TABLE}")
            fcols = [d.name for d in cur.description]
            findings = [dict(zip(fcols, r)) for r in cur.fetchall()]
    low = [n.lower() for n in names]

    def touches(i):
        text = " ".join(str(i.get(k) or "") for k in ("entity_ref", "customer_name", "detail")).lower()
        return any(n in text for n in low)

    def on_measure(i):
        return not measures or bool(set(i.get("affects") or []) & measures)

    def size(i):
        return -abs(float(i.get("amount") or 0))

    typed = [f for f in findings if f.get("records") is not None]
    untyped = [f for f in findings if f.get("records") is None]  # an older findings table: names only
    by_record = sorted([f for f in typed if _id_overlap(f, behind) == "record"], key=size)
    by_customer = sorted([f for f in typed if f not in by_record and _id_overlap(f, behind) == "customer"
                          and on_measure(f)], key=size)
    picked_findings = by_record + by_customer
    if wide:
        picked_findings += sorted([f for f in typed if f not in picked_findings and on_measure(f)], key=size)
    picked = [i for i in issues + untyped if _id_overlap(i, behind) or touches(i)]
    if wide:
        picked += [i for i in issues + untyped if i not in picked and on_measure(i)]
    # Many detector rows of one kind (tax on every euro invoice, a run of zero invoices) read as one list.
    by_type: dict = {}
    for i in picked:
        by_type.setdefault(i["issue_type"], []).append(i)
    lines = [_line(f) for f in picked_findings]
    for kind, items in by_type.items():
        if len(items) > 8:
            for i in [i for i in items if touches(i)][:3]:
                lines.append(f"- [{kind}] {i['detail']}")
            total = sum(float(i["amount"] or 0) for i in items)
            # Each record keeps the start of its own wording: a note's meaning differs record by record.
            each = "; ".join(f"{i['entity_ref']} {i['customer_name'] or ''} {i['event_date'] or ''} "
                             f"{float(i['amount'] or 0):,.2f} ({(i['detail'] or '')[:150]})" for i in items[:25])
            lines.append(f"- [{kind}] {len(items)} records, amounts totalling {total:,.2f} (record, customer, "
                         f"date, amount, detail): {each}")
        else:
            lines += [_line(i) for i in items]
    return {"issues": "\n".join(lines[:MAX_ISSUES]), "names": sorted(names), "wide": bool(wide),
            "verified": len(picked_findings), "behind": behind, "measures": sorted(measures),
            "records": _records(conn, names) if names and not wide else ""}


def _records(conn, names: set[str]) -> str:
    """Raw rows of the customers, invoices and deals the answer names, for the model to look over."""
    pats = [f"%{n.lower()}%" for n in names][:12]
    out = []
    queries = [
        ("INVOICES", "select i.invoice_ref, i.move_type, i.customer_name, i.invoice_date, i.due_date, i.currency, "
                     "i.amount_in_invoice_currency, i.amount as usd, i.amount_open as open_usd, i.days_past_due, "
                     "i.changed_after_posting, o.order_ref, s.reference, s.amount_tax_in_invoice_currency as tax "
                     "from intermediate.int_invoices i left join staging.stg_orders o using (order_id) "
                     "left join staging.stg_invoices s using (invoice_id) "
                     "where lower(i.customer_name) like any(%s) or lower(i.invoice_ref) like any(%s) "
                     "order by i.invoice_date limit 40"),
        ("PAYMENTS", "select p.payment_ref, p.state, p.payment_date, p.amount as usd, p.memo, "
                     "coalesce(c.customer_name, '(no customer)') as payer, "
                     "(select string_agg(i.invoice_ref || ' of ' || i.customer_name, ', ') from staging.stg_invoices si "
                     " join intermediate.int_invoices i using (invoice_id) where si.invoice_id = any(p.invoice_ids)) as pays "
                     "from staging.stg_payments p left join intermediate.int_customers c using (partner_id) "
                     "where lower(coalesce(c.customer_name, '')) like any(%s) or lower(coalesce(p.payment_ref, '')) like any(%s) "
                     "or exists (select 1 from intermediate.int_invoices i where i.invoice_id = any(p.invoice_ids) "
                     "and (lower(i.customer_name) like any(%s) or lower(i.invoice_ref) like any(%s))) "
                     "order by p.payment_date limit 30"),
        ("DEALS", "select d.deal_name, c.customer_name, d.stage, d.is_won, d.is_lost, d.expected_revenue, d.closed_on, "
                  "(select string_agg(o.order_ref || ' ' || o.state || ' ' || o.amount_total || ' ' || o.currency || ' for ' || "
                  " coalesce(oc.customer_name, '?'), '; ') from staging.stg_orders o left join intermediate.int_customers oc "
                  " on oc.partner_id = o.partner_id where o.deal_id = d.deal_id) as orders "
                  "from staging.stg_deals d left join intermediate.int_customers c using (partner_id) "
                  "where lower(coalesce(c.customer_name, '')) like any(%s) or lower(d.deal_name) like any(%s) limit 20"),
    ]
    with conn.cursor() as cur:
        for title, q in queries:
            try:
                cur.execute(q, [pats] * q.count("%s"))
            except Exception as exc:  # a missing table in another warehouse shape: skip, never fail the answer
                conn.rollback() if not conn.autocommit else None
                out.append(f"{title}: unavailable ({type(exc).__name__})")
                continue
            cols = [d.name for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            if rows:
                out.append(f"{title}\n" + "\n".join(json.dumps(r, default=str) for r in rows[:MAX_RECORDS]))
    return "\n\n".join(out)


# A document number a question names: INV/2026/00012, FS-2207, 25-1187.
QUESTION_REF = re.compile(r"\b[A-Z][A-Z0-9]{0,5}/\d{4}/\d+\b|\b[A-Z]{1,4}-\d{3,}\b|\b\d{2,4}-\d{3,}\b")
OWN_REF_SQL = """
    select 1 from staging.stg_invoices where lower(invoice_ref) = %(ref)s
    union all select 1 from staging.stg_payments where lower(payment_ref) = %(ref)s
    union all select 1 from staging.stg_orders where lower(order_ref) = %(ref)s limit 1"""
NAMED_IN_SQL = """
    select payment_ref from intermediate.int_payments where memo ilike %(like)s
    union all select invoice_ref from intermediate.int_invoices where reference ilike %(like)s limit 5"""


def foreign_references(conn, question: str) -> list[str]:
    """Documents the question names that are no record in these books, only words in a memo or a
    reference: what they say and whether they are settled is not held here."""
    out = []
    for ref in dict.fromkeys(QUESTION_REF.findall(question or "")):
        if _q(conn, OWN_REF_SQL, {"ref": ref.lower()}):
            continue
        where = [r[0] for r in _q(conn, NAMED_IN_SQL, {"like": f"%{ref}%"}) if r[0]]
        if where:
            out.append(f"{ref}, which the question names, is not a record in these books (no invoice, payment "
                       f"or order carries it); it is only named in the memo or reference of {', '.join(where)}, so "
                       "what it covers and whether it is settled are not held here")
    return out


def budget(verified: int) -> tuple[int, int]:
    """How many caveats, and how many characters in all, an answer may carry: more verified findings
    inside the figure earn more room, up to MAX_CAVEATS and MAX_ROOM."""
    n = max(0, int(verified or 0))
    return min(MAX_CAVEATS, BASE_CAVEATS + n), min(MAX_ROOM, CAVEAT_ROOM + PER_FINDING_ROOM * n)


def prompt(question: str, sql: str, rows: list[dict], answer, explanation: str, found: dict) -> str:
    """The reviewer's prompt: the answer, the issues and records behind it, and the rules. With a ledger
    (`ledger_text`), the problems inside the figure come first and there is no budget in characters;
    without one, the rules carry the old budget."""
    shown = json.dumps(rows[:30], default=str)
    head = (f"QUESTION\n{question}\n\nQUERY\n{sql}\n\nRESULT ({len(rows)} rows)\n{shown}\n\n"
            f"ANSWER GIVEN\n{json.dumps(answer, default=str)}\n{explanation}\n\n")
    records = f"RECORDS BEHIND THE ANSWER\n{found['records']}\n\n" if found.get("records") else ""
    if "ledger_text" in found:
        others = "\n".join(x for x in (found.get("issues") or "").splitlines() if not x.startswith("- [verified finding"))
        return (head + f"THE LEDGER: KNOWN PROBLEMS IN THE RECORDS BEHIND THIS FIGURE, BY RECORD ID\n"
                f"{found['ledger_text'] or '(none)'}\n\n"
                f"OTHER ISSUES THE DETECTORS FOUND ({'company-wide figure' if found['wide'] else 'touching what the answer names'})\n"
                f"{others or '(none)'}\n\n" + records
                + REVIEW_RULES.replace(BUDGET_RULE, LEDGER_WRITE) + " " + LEDGER_RULES)
    count, room = budget(found.get("verified", 0))
    return (head + f"ISSUES FOUND IN THE BOOKS ({'company-wide figure: all issues inside the measure' if found['wide'] else 'touching what the answer names'})\n"
            f"{found['issues'] or '(none)'}\n\n" + records
            + REVIEW_RULES.format(count=count, room=room))


BUDGET_RULE = "Write at most {count} caveats, together under {room} characters (a reader takes in no more), "
LEDGER_WRITE = "Write at most 14 caveats, each under 400 characters, "
LEDGER_RULES = (
    "The ledger lists, by record id, every known problem whose records sit inside this figure and how much "
    "of the figure they are. Every entry marked MUST DISCLOSE needs a caveat that names at least one of its "
    "records exactly as the ledger writes it; code checks this and adds a plain line for any you leave out, "
    "so leave none out. Optional entries are yours to judge. For each problem say what happened, in order, "
    "with dates and references (an amount added to the order after its invoice; a deal won and then moved "
    "back to an open stage), and whose money it really is when the records say so: a memo or reference "
    "naming another company's invoice means the money is that company's, so say so plainly, never 'may'. "
    "For a count, sum, rate or ranking, give the figure without EACH problem separately, worked out from "
    "the records (for example 'without the two supplier purchases: 81 won of 100, 81.00%'), before any "
    "all-in corrected figure. An entry whose records carry none of this figure is money the figure leaves "
    "out (owed back to us with no invoice, a receipt applied to nothing): say what it is and whose it is. "
    "An entry outside this figure is a problem on the same measure in records the figure does not count: "
    "mention it when the figure leaves out something that belongs in it (a deal won and moved back to an "
    "open stage, an order whose total grew after it was invoiced), not when a period or a filter the "
    "question asked for rightly leaves it out. "
    "Final self-check before you answer: for every record the figure leaves out because it is cancelled, "
    "draft, reversed, moved to another date or corrected (the ledger lists them, and so do your own checks), "
    "say whether it is rightly left out or looks wrong to drop, and when it looks wrong give the figure with "
    "it restored. Silence about a left-out record is the commonest way a figure is quietly short. "
    "The headline stays the books figure: a restated answer must start with the "
    "figure the answer gave, and a corrected figure goes after it or in a caveat."
)


def join(explanation: str, caveats: list[str]) -> str:
    """The explanation's first sentence with every caveat after it."""
    caveats = [c.strip() for c in caveats or [] if c and c.strip()]
    if not caveats:
        return explanation
    first = re.split(r"(?<=[.!?])\s+", (explanation or "").strip(), maxsplit=1)[0][:220]
    return first + " Caveat: " + " ".join(caveats)


CAVEAT_ROOM = 470  # the room with no verified finding inside the figure: about 700 characters with the first sentence
PER_FINDING_ROOM = 110  # more room for each verified finding inside the figure
MAX_ROOM = 900
BASE_CAVEATS = 5
MAX_CAVEATS = 8
CAVEAT_MAX = 300  # one caveat longer than this is a runaway, not a caveat


REFERENCE = re.compile(r"\b[A-Z]{1,}[A-Z0-9]*/\d{4}/\d+\b|\b[A-Z]{1,3}\d{4,}\b|\b[A-Z]+-\d+\b|\b\d{4}-\d{2}-\d{2}\b")
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def first_number(value) -> float | None:
    """The first figure in an answer, reading past record references and dates."""
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    text = REFERENCE.sub(" ", re.sub(r"(?<=\d),(?=\d{3})", "", text))
    m = NUMBER.search(text)
    return float(m.group(0)) if m else None


def books_first(answer, proposed: str) -> bool:
    """Whether a restated answer starts with the books figure: its first number is the answer's first."""
    books, said = first_number(answer), first_number(proposed or "")
    return books is None or (said is not None and abs(said - books) < 0.006)


def corrected_line(proposed: str) -> str:
    """A restated answer that did not lead with the books figure, as a caveat: 'Without ...: X'."""
    text = (proposed or "").strip().rstrip(".")
    m = re.match(r"(?i)^\$?(-?[\d,]+(?:\.\d+)?%?)\s+(?:\w+\s+){0,3}?(without|excluding|less|net of|leaving out)\s+(.+)$",
                 text)
    if m:
        return f"{m.group(2).capitalize()} {m.group(3)}: {m.group(1)}."
    return f"Corrected figure, not the books figure: {text}."


def _numbers(text: str) -> list[float]:
    text = REFERENCE.sub(" ", re.sub(r"(?<=\d),(?=\d{3})", "", text or ""))
    return [float(x) for x in NUMBER.findall(text)]


def backed(proposed: str, sources: list[str]) -> bool:
    """Whether every figure in a replacement answer appears in the rows the draft or the reviewer's checks
    returned: a misread is fixed only with what the books themselves say. Small whole numbers (counts,
    days, months) are let through, since a count is read off the rows rather than printed in them."""
    have = {round(abs(v), 2) for t in sources for v in _numbers(t)}
    for v in _numbers(proposed):
        if v.is_integer() and abs(v) < 100:
            continue
        if round(abs(v), 2) not in have:
            return False
    return bool(proposed.strip())


def revised(answer, proposed: str):
    """The reviewer's restated answer, used only when it starts with the books figure and keeps every
    number the original answer gave."""
    proposed = (proposed or "").strip()
    if not proposed or not books_first(answer, proposed):
        return None
    flat = re.sub(r"(?<=\d),(?=\d{3})", "", proposed)
    numbers = re.findall(r"-?\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d{3})", "", json.dumps(answer, default=str)))
    for n in numbers:
        v = float(n)
        if v.is_integer() and abs(v) < 1000 and len(numbers) > 3:
            continue
        if not any(abs(float(x) - v) < 0.006 for x in re.findall(r"-?\d+(?:\.\d+)?", flat)):
            return None
    return proposed


def merge(explanation: str, caveats: list[str], room: int = CAVEAT_ROOM) -> str:
    """The explanation's first sentence with the caveats after it, kept short enough to be read whole:
    caveats come most material first, and one that would push past the room is left out."""
    caveats = [c.strip() for c in caveats or [] if c and c.strip() and len(c.strip()) <= CAVEAT_MAX]
    if not caveats:
        return explanation
    kept, used = [], 0
    for c in caveats:
        if kept and used + len(c) > room:
            break
        kept.append(c)
        used += len(c) + 1
    first = re.split(r"(?<=[.!?])\s+", (explanation or "").strip(), maxsplit=1)[0][:220]
    return first + " Caveat: " + " ".join(kept)


# The investigating review: the reviewer may run a few read-only queries before it writes the caveats.
MAX_CHECKS = 4
CHECK_ROWS_SHOWN = 40

INVESTIGATE_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["check", "final"]},
        "sql": {"type": "string", "description": "One read-only PostgreSQL SELECT when action is check, else empty."},
        "why": {"type": "string", "description": "What this check looks for, or empty."},
        "status": {"type": "string", "enum": ["keep", "answer", "not_answerable"],
                   "description": "final only: keep the drafted status; 'answer' when the drafted reply declined "
                                  "but the books hold the figure; 'not_answerable' when the question needs "
                                  "something the warehouse does not hold."},
        "caveats": REVIEW_SCHEMA["properties"]["caveats"],
        "answer": {"type": "string",
                   "description": "final only: the restated answer, or empty to keep the drafted one. When "
                                  "status is 'answer', the answer itself."},
        "fixes": {"type": "string", "enum": ["nothing", "misread", "books"],
                  "description": "final only: 'misread' when 'answer' replaces a drafted answer that does not "
                                 "say what the books say; 'books' when it corrects the books' own figure; "
                                 "'nothing' when 'answer' is empty."},
    },
    "required": ["action", "sql", "why", "status", "caveats", "answer", "fixes"],
}

MISREAD_RULE = (
    "Separate two kinds of wrong answer. A MISREAD is a draft that does not say what the books say: it "
    "read the wrong record, row or column (an amount in one currency labelled as another, the wrong deal "
    "as the newest), left out part of what was asked, or said a record does not exist when the books hold "
    "it. Then give fixes 'misread' and in 'answer' the whole reply as the books state it, every figure "
    "taken from the rows above or from a check you ran (run one to compute any sum or count you give); "
    "code replaces the draft with it. A BOOKS problem is a figure the books hold that is itself wrong (a "
    "duplicate, a test account): then fixes 'books', the books figure stays first and the corrected one "
    "goes after it. "
)

INVESTIGATE_RULES = (
    "Before you write, you may CHECK the books yourself with up to {left} more read-only SELECT queries "
    "(action 'check'), over the same schemas. Use them to look at the records behind this answer for "
    "anything that qualifies it, including kinds of problem no issue above names: compare each record "
    "with the ones it links to (a payment with its invoice: same currency, an amount that fits, a memo "
    "that agrees; a credit note with its invoice: date order, currency; an order with its invoices and its "
    "deal: value, currency, count; a deal's stage with its flags and probability), and with records of "
    "its own kind (one far out of line, one repeated, one customer's records that differ from everyone "
    "else's). For a company-wide figure (a total, a count, an average, a rate, a ranking), spend one check "
    "breaking it down by customer (and by currency where amounts are involved) to see what drives it: one "
    "customer whose records behave unlike everyone else's (many tiny deals, an amount far out of line, a "
    "different currency) qualifies the figure, and the answer should give it with and without that part. "
    "When the figure is a count, sum, rate or ranking and problems sit inside it, use a check to compute "
    "the figure without each problem separately, from the records, so each caveat can give it. "
    "The change history (intermediate.int_record_changes) shows money and status fields changed after a "
    "record was committed; use it to say what happened in order. "
    "Read references and memos for what they say. Check only what bears on this answer. When "
    "you have seen enough, give action 'final'. "
    + MISREAD_RULE +
    "Status: keep the drafted status unless the checks show otherwise. Use 'answer' only when the drafted "
    "reply declined but the warehouse holds the figure in its own fields (give it in 'answer' with its "
    "caveats). A figure that needs records sorted into a group no field records (an industry, a crop, a "
    "product or customer type), by reading words in names, references or memos, is not held: keep a "
    "decline, and decline an answer built that way. Use 'not_answerable' when the question asks for "
    "something the warehouse does not hold at all (what actually reached the bank, what a customer "
    "intended, a date or rate no field records, a reason no note states, a document that is not a record "
    "in these books and is only named in a memo or reference, such as another company's invoice or one "
    "from a year before the books start): then say in the caveats what is missing and what the books do "
    "show."
)


def investigate(conn, dom, model, system: str, question: str, sql: str, rows: list[dict], answer, explanation: str,
                status: str, found: dict, not_loaded: list[str], run) -> dict:
    """The review with checks: up to MAX_CHECKS read-only queries, then the final caveats, answer and status.
    `run(sql) -> {"ok", "rows", "error"}` executes a check through the warehouse's read-only path."""
    checks = []
    base = prompt(question, sql, rows, answer, explanation, found)
    if status == "not_answerable":
        base = base.replace("ANSWER GIVEN", "ANSWER GIVEN (the draft DECLINED this question)", 1)
    missing = ("\n\nTHE WAREHOUSE DOES NOT HOLD: " + "; ".join(not_loaded)) if not_loaded else ""
    for _ in range(MAX_CHECKS + 1):
        left = MAX_CHECKS - len(checks)
        done = "".join(f"\n- {c['why']}\n  SQL: {c['sql']}\n  FOUND: {c['found']}" for c in checks)
        text = (base + missing + ("\n\nYOUR CHECKS SO FAR" + done if done else "") + "\n\n"
                + (INVESTIGATE_RULES.format(left=left) if left > 0 else
                   "No checks are left: give action 'final' now."))
        out = model(system, text, INVESTIGATE_SCHEMA)
        if out.get("action") == "check" and left > 0 and (out.get("sql") or "").strip():
            got = run(out["sql"])
            found_text = (json.dumps(got["rows"][:CHECK_ROWS_SHOWN], default=str) if got["ok"]
                          else "ERROR: " + str(got["error"])[:300])
            checks.append({"sql": out["sql"], "why": out.get("why", ""), "found": found_text[:4000]})
            continue
        out["checks"] = checks
        return out
    return {"action": "final", "caveats": [], "answer": "", "status": "keep", "checks": checks}
