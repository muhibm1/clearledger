"""The caveat ledger: every known problem whose records sit inside a figure, with how much of the figure
it is, and a check that the answer discloses each one.

`build` joins the onboarding findings and the detectors' rows to the records behind the figure (from
`lineage.py`) by id, and works out in SQL how much of the figure the overlapping records are, on the
measure the answer reads. The reviewer writes the caveats from the ledger; `enforce` then adds, from a
template, every verified finding on the measure that no caveat names. So every verified finding inside a
figure is disclosed with it, whatever the model left out.
"""

import re

from . import review as reviewing

MAX_CAVEATS = 14
CAVEAT_CHARS = 400
DETAIL_CHARS = 300
REFS_SHOWN = 6
KINDS = ("invoice", "payment", "order", "deal", "customer")
RECORD_KINDS = ("invoice", "payment", "order", "deal")

# The measure an answer reads, most specific first: the kind of record it sums, and the SQL giving each
# such record's amount on that measure with the records it links to.
_INVOICES = """select i.invoice_id, {col}, i.customer_key,
       coalesce((select array_agg(o.order_id) from staging.stg_orders o where i.invoice_id = any(o.invoice_ids)),
                case when i.order_id is null then '{{}}'::int[] else array[i.order_id] end),
       case when i.deal_id is null then '{{}}'::int[] else array[i.deal_id] end, array[i.invoice_id], '{{}}'::int[]
    from intermediate.int_invoices i where i.invoice_id = any(%(ids)s)"""
AMOUNTS = {
    "past_due": ("invoice", _INVOICES.format(col="i.amount_past_due")),
    "open": ("invoice", _INVOICES.format(col="i.amount_open")),
    "cash": ("payment", """select p.payment_id, p.amount, p.customer_key, '{}'::int[], '{}'::int[], p.invoice_ids,
       array[p.payment_id] from intermediate.int_payments p where p.payment_id = any(%(ids)s)"""),
    "billed": ("invoice", _INVOICES.format(col="i.amount")),
    "deals": ("deal", """select d.deal_id, d.expected_revenue, c.customer_key,
       coalesce((select array_agg(o.order_id) from staging.stg_orders o where o.deal_id = d.deal_id), '{}'),
       array[d.deal_id], '{}'::int[], '{}'::int[]
    from staging.stg_deals d left join intermediate.int_customers c using (partner_id) where d.deal_id = any(%(ids)s)"""),
}
MEASURE_ORDER = ("past_due", "open", "cash", "billed", "deals")
# Measures whose records count only while they carry money on it: a paid invoice is not in what is open.
NONZERO = {"past_due", "open"}

RESOLVE_SQL = """
    select 'invoice', invoice_id, invoice_ref from staging.stg_invoices where lower(invoice_ref) = any(%(invoice)s)
    union all select 'payment', payment_id, payment_ref from staging.stg_payments where lower(payment_ref) = any(%(payment)s)
    union all select 'order', order_id, order_ref from staging.stg_orders where lower(order_ref) = any(%(order)s)
    union all select 'deal', deal_id, deal_name from staging.stg_deals where lower(deal_name) = any(%(deal)s)
    union all select distinct 'customer', customer_key, customer_name from intermediate.int_customers
        where lower(customer_name) = any(%(customer)s)"""
CHANGES_SQL = """
    select kind, record_id, reference, field, old_value, new_value, new_version_at::date
    from intermediate.int_record_changes
    where after_confirmed and ((kind = 'invoice' and record_id = any(%(invoice)s))
        or (kind = 'payment' and record_id = any(%(payment)s)) or (kind = 'order' and record_id = any(%(order)s))
        or (kind = 'deal' and record_id = any(%(deal)s)))
    order by kind, record_id, new_version_at limit 200"""


def _ids(records: dict | None) -> dict[str, set]:
    return {k: set((records or {}).get(k) or []) for k in KINDS}


def _measure(measures: set, figure: dict[str, set]) -> str | None:
    """The measure whose records the figure holds, most specific first; None when it holds none."""
    wanted = [m for m in MEASURE_ORDER if m in (measures or set())] + list(MEASURE_ORDER)
    return next((m for m in wanted if figure[AMOUNTS[m][0]]), None)


def _amounts(conn, measure: str | None, figure: dict[str, set]) -> list[tuple]:
    """Each primary record of the figure: (id, amount, customer_key, order ids, deal ids, invoice ids, payment ids)."""
    if not measure:
        return []
    kind, sql = AMOUNTS[measure]
    return reviewing._q(conn, sql, {"ids": sorted(figure[kind])})


def _split_refs(text: str) -> list[str]:
    return [r.strip() for r in re.split(r",\s+", text or "") if r.strip()]


def _load(conn, issues_table: str) -> tuple[list[dict], list[dict]]:
    """The verified findings and the detector rows, as dicts."""
    def rows(sql):
        with conn.cursor() as cur:
            cur.execute(sql)
            cols = [d.name for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
    issues = rows(f"select issue_type, entity_kind, entity_ref, customer_key, customer_name, amount, affects, detail "
                  f"from {issues_table}") if issues_table else []
    with conn.cursor() as cur:
        cur.execute("select to_regclass(%s)", (reviewing.FINDINGS_TABLE,))
        there = cur.fetchone()[0]
    findings = rows(f"select * from {reviewing.FINDINGS_TABLE} order by issue_id") if there else []
    return [f for f in findings if f.get("records") is not None], issues


def _resolve(conn, issues: list[dict]) -> None:
    """Gives each detector row typed ids, from its reference as the books write it."""
    wanted = {k: set() for k in KINDS}
    for i in issues:
        kind = (i.get("entity_kind") or "").lower()
        if kind in wanted:
            for r in [i.get("entity_ref") or ""] + _split_refs(i.get("entity_ref") or ""):
                if r.strip():
                    wanted[kind].add(r.strip().lower())
    found: dict = {}
    if any(wanted.values()):
        for kind, rid, ref in reviewing._q(conn, RESOLVE_SQL, {k: sorted(v) for k, v in wanted.items()}):
            found.setdefault((kind, (ref or "").lower()), set()).add(rid)
    for i in issues:
        kind = (i.get("entity_kind") or "").lower()
        refs = [i.get("entity_ref") or ""] + _split_refs(i.get("entity_ref") or "")
        recs = []
        for r in refs:
            for rid in found.get((kind, r.strip().lower()), ()):
                recs.append({"kind": kind, "id": rid, "ref": r.strip()})
        i["records"] = list({(r["kind"], r["id"]): r for r in recs}.values())
        for k in RECORD_KINDS:
            i[reviewing.FINDING_ID_COLUMNS[k]] = sorted({r["id"] for r in recs if r["kind"] == k})
        keys = {r["id"] for r in recs if r["kind"] == "customer"}
        if i.get("customer_key") is not None:
            keys.add(i["customer_key"])
        i["customer_keys"] = sorted(keys)


def _entry(item: dict, figure: dict[str, set], customer_level: set, primary: list[tuple], measure: str | None,
           measures: set, wide: bool, located: bool, loose: set = frozenset(), outside_ok: bool = False) -> dict | None:
    """One ledger entry for a finding or detector row, or None when it does not touch the figure.

    `loose` holds the payments no invoice absorbs (refunds paid out, receipts applied to nothing);
    `outside_ok` lists, for a company-wide figure not cut to a period, verified problems it does not count."""
    own = {k: set(item.get(reviewing.FINDING_ID_COLUMNS[k]) or []) for k in KINDS}
    on_measure = not measures or bool(set(item.get("affects") or []) & set(measures))
    finding = item.get("issue_type") == "onboarding_finding"
    by_id = {(r.get("kind"), r.get("id")): r.get("ref") for r in item.get("records") or []}
    hit = {k: own[k] & figure[k] for k in RECORD_KINDS}
    via, refs = "", []
    if any(hit.values()):
        via = "record"
        refs = [by_id.get((k, i)) or str(i) for k in RECORD_KINDS for i in sorted(hit[k])]
    elif not any(own[k] for k in RECORD_KINDS) and own["customer"] & figure["customer"]:
        via = "customer"
        hit["customer"] = own["customer"] & figure["customer"]
        refs = [by_id.get(("customer", k)) or item.get("customer_name") or str(k) for k in sorted(hit["customer"])]
    inside = bool(via) and located
    none_on_it = outside = False
    if via and primary:
        matched = [p for p in primary
                   if (via == "customer" and p[2] in hit["customer"])
                   or p[0] in hit[AMOUNTS[measure][0]] or set(p[3] or []) & hit["order"]
                   or set(p[4] or []) & hit["deal"] or set(p[5] or []) & hit["invoice"]
                   or set(p[6] or []) & hit["payment"]]
        if measure in NONZERO:
            matched = [p for p in matched if abs(float(p[1] or 0)) >= 0.005]
        # A verified finding on what is open or late whose records carry none of it, but which names money
        # no invoice absorbs (a refund owed back, a receipt applied nowhere), is something the figure misses.
        # Such money always bears on what is open: it is a credit against it or owed back on top of it.
        none_on_it = (not matched and finding and bool(item.get("verified")) and measure in NONZERO
                      and (on_measure or measure == "open") and bool(own["payment"] & set(loose)))
        on_measure = on_measure or bool(none_on_it)
        if not matched and not none_on_it:
            return None
        amount, count = round(sum(float(p[1] or 0) for p in matched), 2), len(matched) or len(refs)
    elif via:
        amount, count = None, len(refs)
    elif (not wide and own["customer"] & customer_level and on_measure) or (wide and not located and on_measure):
        # Today's join: a finding on the customer an answer is about, or any finding on a company-wide
        # measure when the figure's own records are unknown. Shown to the reviewer, never enforced.
        via, refs = "customer" if not wide else "measure", _split_refs(item.get("entity_ref") or "")
        amount, count, inside = None, len(refs), False
    elif outside_ok and wide and located and finding and item.get("verified") and measure in (item.get("affects") or []):
        # A company-wide figure whose records are known: a verified problem on its measure that none of
        # them carry may be something the figure leaves out (a deal won and moved back to an open stage).
        # Shown to the reviewer, never enforced: a period or a filter may rightly leave it out.
        via, refs, outside = "outside", _split_refs(item.get("entity_ref") or ""), True
        amount, count, inside = None, len(refs), False
        # The figure's own kind of record first (a deal, for a total of deals).
        outside = "same kind" if own[AMOUNTS[measure][0]] else True
    else:
        return None
    return {"id": (f"finding:{item['issue_id']}" if finding and item.get("issue_id") is not None
                   else f"{item.get('issue_type')}:{item.get('entity_ref')}"),
            "type": item.get("issue_type"), "refs": [r for r in dict.fromkeys(refs) if r],
            "customer": item.get("customer_name") or "", "overlap_amount": amount, "overlap_count": count,
            "detail": (item.get("detail") or "").strip(), "on_measure": on_measure,
            "verified": bool(item.get("verified")) if finding else False, "inside": inside, "via": via,
            "none_on_it": bool(none_on_it), "outside": bool(outside), "same_kind": outside == "same kind"}


LOOSE_SQL = """select payment_id from intermediate.int_payments where payment_id = any(%(ids)s)
    and (payment_type = 'outbound' or coalesce(cardinality(invoice_ids), 0) = 0)"""


def build(conn, issues_table: str, figure_records: dict | None, measures, wide: bool, behind: dict | None = None,
          outside: bool = False) -> list[dict]:
    """Every finding and detector row whose records sit inside the figure, most material first.

    `figure_records` comes from lineage; when it is empty the records the answer names (`behind`, from
    review.answer_records) stand in, as before. A non-wide answer also takes one hop out from its records.
    `outside` also lists, as optional entries, verified problems on the measure that the figure does not
    count (for a company-wide figure not cut to a period)."""
    measures = set(measures or [])
    figure = _ids(figure_records)
    located = any(figure.values())
    behind = behind or {}
    if not wide and behind.get("ids"):
        for k in KINDS:
            figure[k] |= set(behind["ids"].get(k) or [])
        if any(figure[k] for k in RECORD_KINDS):
            for kind, rid in reviewing._q(conn, reviewing.EXPAND_SQL, {k: sorted(figure[k]) for k in KINDS}):
                if rid is not None:
                    figure[kind].add(rid)
        located = located or any(figure.values())
    customer_level = set(behind.get("customer_level") or [])
    findings, issues = _load(conn, issues_table)
    _resolve(conn, issues)
    measure = _measure(measures, figure)
    primary = _amounts(conn, measure, figure)
    paid_out = sorted({p for f in findings for p in f.get(reviewing.FINDING_ID_COLUMNS["payment"]) or []})
    loose = {r[0] for r in reviewing._q(conn, LOOSE_SQL, {"ids": paid_out})} if paid_out and measure in NONZERO else set()
    out = [e for e in (_entry(i, figure, customer_level, primary, measure, measures, wide, located, loose, outside)
                       for i in findings + issues) if e]
    out += changes(conn, figure, measures) if located else []
    out.sort(key=lambda e: (not required(e), not e["verified"], bool(e.get("outside")) and not e.get("same_kind"),
                            -abs(e["overlap_amount"] or 0)))
    return out


def finding_names(conn) -> dict:
    """What the verified findings name: their references and customers (lower-cased) and record ids by
    kind, for the check that a query does not filter them out."""
    refs: set[str] = set()
    ids = {k: set() for k in KINDS}
    findings, _ = _load(conn, "")
    for f in findings:
        if not f.get("verified"):
            continue
        refs |= {r.lower() for r in _split_refs(f.get("entity_ref") or "")}
        refs |= {str(r.get("ref")).lower() for r in f.get("records") or [] if r.get("ref")}
        if f.get("customer_name"):
            refs.add(f["customer_name"].lower())
        for k in KINDS:
            ids[k] |= set(f.get(reviewing.FINDING_ID_COLUMNS[k]) or [])
    return {"refs": {r for r in refs if len(r) >= 3}, "ids": ids}


def changes(conn, figure: dict[str, set], measures: set) -> list[dict]:
    """Records in the figure whose money or status changed after they were confirmed (posted, ordered,
    won), as optional entries, one per record."""
    rows = reviewing._q(conn, CHANGES_SQL, {k: sorted(figure[k]) for k in RECORD_KINDS})
    by: dict = {}
    for kind, rid, ref, field, old, new, when in rows:
        by.setdefault((kind, rid, ref), []).append(f"{field} {old} -> {new} on {when}")
    return [{"id": f"changed:{kind}:{rid}", "type": "changed_after_confirmed", "refs": [ref or str(rid)],
             "customer": "", "overlap_amount": None, "overlap_count": 1,
             "detail": f"{ref} changed after it was confirmed: " + "; ".join(what[:4]) + ".",
             "on_measure": True, "verified": False, "inside": True, "via": "record"}
            for (kind, rid, ref), what in by.items()]


def required(entry: dict) -> bool:
    """Whether an answer must disclose this entry: a verified finding, on the answer's measure, inside it."""
    return bool(entry.get("verified") and entry.get("on_measure") and entry.get("inside"))


def money(v) -> str:
    return f"{float(v):,.2f}"


def _named(text: str, ref: str) -> bool:
    """Whether a text names a reference, not as part of a longer one."""
    ref = (ref or "").strip()
    return bool(ref) and re.search(r"(?<![A-Za-z0-9])" + re.escape(ref) + r"(?![A-Za-z0-9])", text or "",
                                   re.IGNORECASE) is not None


def uncovered(entries: list[dict], caveats: list[str]) -> list[dict]:
    """The entries an answer must disclose that no caveat names by one of their records (or, for a
    customer-level entry, by the customer's name)."""
    text = "\n".join(c for c in caveats or [] if isinstance(c, str))
    out = []
    for e in entries:
        if not required(e):
            continue
        names = list(e.get("refs") or []) + ([e["customer"]] if e.get("via") == "customer" and e.get("customer") else [])
        if not any(_named(text, n) for n in names):
            out.append(e)
    return out


def trim(text: str, limit: int) -> str:
    """The text cut at the last sentence end under `limit` characters (or at a word, if none)."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    ends = [m.end() for m in re.finditer(r"[.!?](?=\s|$)", cut)]
    if ends and ends[-1] > limit // 3:
        return cut[:ends[-1]].strip()
    return cut.rsplit(" ", 1)[0].rstrip(",;:") + "..."


def _refs_text(refs: list[str]) -> str:
    shown = ", ".join(refs[:REFS_SHOWN])
    return shown + (f" and {len(refs) - REFS_SHOWN} more" if len(refs) > REFS_SHOWN else "")


def _share(e: dict) -> str:
    if e.get("none_on_it"):
        return "its records carry none of this figure"
    if e.get("overlap_amount") is not None:
        return f"{money(e['overlap_amount'])} of this figure"
    n = e.get("overlap_count") or 0
    return f"{n} record{'s' if n != 1 else ''} in this figure"


def line(e: dict) -> str:
    """One entry as a caveat, from the template."""
    return f"{_refs_text(e['refs'])} ({_share(e)}): {trim(e['detail'], DETAIL_CHARS)}"


def code_lines(missing: list[dict], slots: int) -> list[str]:
    """Template caveats for the entries no caveat names, at most `slots` lines (at least one): the
    largest one per line, the smallest grouped by type."""
    if not missing:
        return []
    slots = max(1, slots)
    if len(missing) <= slots:
        return [line(e) for e in missing]
    each, rest = missing[:slots - 1], missing[slots - 1:]
    groups: dict = {}
    for e in rest:
        groups.setdefault(e.get("type") or "finding", []).append(e)
    grouped = []
    for kind, items in groups.items():
        refs = [r for e in items for r in e["refs"]]
        total = sum(float(e["overlap_amount"] or 0) for e in items)
        what = "; ".join(trim(e["detail"], 120) for e in items[:3])
        grouped.append(f"{len(items)} more {kind.replace('_', ' ')} entries, {_refs_text(refs)}"
                       + (f" ({money(total)} of this figure)" if total else "") + f": {what}")
    if len(grouped) > slots - len(each):
        refs = [r for e in rest for r in e["refs"]]
        total = sum(float(e["overlap_amount"] or 0) for e in rest)
        grouped = [f"{len(rest)} more verified findings inside this figure, {_refs_text(refs)}"
                   + (f" ({money(total)} of it)" if total else "") + ": "
                   + "; ".join(trim(e["detail"], 100) for e in rest[:3])]
    return [line(e) for e in each] + grouped


def enforce(entries: list[dict], caveats: list[str]) -> tuple[list[str], list[dict]]:
    """The caveats with a template line added for every required entry the reviewer left out, at most
    MAX_CAVEATS in all, and the entries marked with who covered them."""
    caveats = [trim(c, CAVEAT_CHARS) for c in caveats or [] if isinstance(c, str) and c.strip()][:MAX_CAVEATS]
    missing = uncovered(entries, caveats)
    if missing and len(caveats) >= MAX_CAVEATS:
        # Room for the code's lines comes from the reviewer's least material caveats that disclose
        # no required entry.
        needed = min(len(missing), 3)
        keep = []
        for c in reversed(caveats):
            if needed and not any(required(e) and any(_named(c, r) for r in e["refs"]) for e in entries):
                needed -= 1
                continue
            keep.append(c)
        caveats = list(reversed(keep))
    added = code_lines(missing, MAX_CAVEATS - len(caveats))
    missed = {id(e) for e in missing}
    text = "\n".join(caveats)
    marked = [{**e, "covered_by": "code" if id(e) in missed
               else "reviewer" if required(e) or any(_named(text, r) for r in e["refs"]) else ""}
              for e in entries]
    return caveats + added, marked


def lines(entries: list[dict], limit: int = 40) -> str:
    """The ledger as the reviewer reads it: what must be disclosed first, then what it may use."""
    out = []
    for e in entries[:limit]:
        tag = "MUST DISCLOSE, verified finding" if required(e) else (
            "optional, " + ("verified finding" if e["verified"] else str(e["type"]).replace("_", " "))
            + ("" if e["on_measure"] else ", other measure")
            + ("" if e["inside"] else ", outside this figure" if e.get("outside") else ", not shown to be inside"))
        where = (f"inside this figure: {_refs_text(e['refs'])}, {_share(e).replace(' of this figure', ' of it')}"
                 if e["inside"] else f"records: {_refs_text(e['refs'])}")
        out.append(f"- [{tag}] {where}. {trim(e['detail'], 600)}")
    return "\n".join(out)
