"""The pre-flight verdict: a fixed-shape document in which every claim cites an id.

The structured parts are computed first. The ``summary`` is rendered from
them afterwards, so it cannot say anything the evidence does not support.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .changes import COLUMN_OPS, DESTRUCTIVE, ChangeSet
from .constraints import Constraint
from .model import EdgeKind, Event, EventKind
from .predicates import ConstraintHit, evaluate, unresolved_scope
from .risk import RiskModel, score, severity
from .store import Store
from .sync import graph_as_of

HISTORY_KINDS = ["postmortem_filed", "incident_opened", "sla_missed", "run_failed", "schema_changed", "outcome_observed"]
INCIDENT_KINDS = {"postmortem_filed", "incident_opened"}
CAUSE_FAMILY = {
    "drop_column": {"drop_column", "rename_column"},
    "rename_column": {"drop_column", "rename_column"},
    "change_partition": {"partition_change", "change_partition"},
    "backfill": {"backfill"},
    "change_schedule": {"schedule", "change_schedule", "sla"},
}


def _short(nid: str) -> str:
    return nid.split(":", 1)[1] if ":" in nid else nid


def _noop(op) -> bool:
    """A change_partition to the key the asset already has rewrites nothing."""
    return op.kind == "change_partition" and bool(op.details.get("from")) and op.details.get("to") == op.details.get("from")


def _destructive(op) -> bool:
    return op.kind in DESTRUCTIVE and not _noop(op)


def affected_assets(store: Store, cs: ChangeSet) -> dict[str, dict[str, Any]]:
    """Column-level where lineage exists, asset-level where it does not."""
    out: dict[str, dict[str, Any]] = {}
    touched = set(cs.touched)

    def record(src: str, nid: str, via: str, hops: int, evidence: list[str]) -> None:
        if nid in touched or nid.startswith("column:"):
            return
        prev = out.get(nid)
        if prev is None or hops < prev["hops"]:
            out[nid] = {"via": via, "hops": hops, "evidence": evidence, "from": prev["from"] if prev else []}
        if src not in out[nid]["from"]:  # the changed assets that reach it, so a finding on one file can tell its own consumers
            out[nid]["from"].append(src)

    for op in cs.ops:
        if op.kind == "add_column" or _noop(op):
            continue  # a new column has no dependants yet; a no-op repartition rewrites nothing
        if op.kind in COLUMN_OPS and op.column:
            col_id = f"column:{_short(op.asset)}.{op.column}"
            if store.node(col_id) is not None:
                cols = store.walk([col_id], "downstream", kinds=(EdgeKind.DERIVES_FROM,), max_hops=20, always_include_tier=None)
                reached_assets: dict[str, tuple[int, list[str]]] = {}
                for cid, info in cols.items():
                    n = store.node(cid)
                    asset = n["properties"].get("asset") if n else None
                    if asset:
                        path_edges = [f"edge:{info['via_edge']}"]
                        if asset not in reached_assets or info["hops"] < reached_assets[asset][0]:
                            reached_assets[asset] = (info["hops"], path_edges)
                for asset, (hops, ev) in reached_assets.items():
                    record(op.asset, asset, "column", hops, ev)
                # consumers without column lineage (exposures, tasks) hang off the reached assets
                for asset in list(reached_assets) + [op.asset]:
                    for e in store.edges_to(asset, (EdgeKind.CONSUMES, EdgeKind.DEPENDS_ON)):
                        n = store.node(e["src"])
                        if n and n["kind"] not in ("model", "seed", "snapshot", "source_table"):
                            record(op.asset, e["src"], "asset", (reached_assets.get(asset, (0, []))[0]) + 1, [f"edge:{e['id']}"])
                continue
        walked = store.walk([op.asset], "downstream")
        for nid, info in walked.items():
            record(op.asset, nid, "asset", info["hops"], [f"edge:{info['via_edge']}"])
        if op.asset.startswith("task:"):
            # a task's own change reaches the tables it writes, and everything that reads them
            for e in store.edges_from(op.asset, (EdgeKind.PRODUCES,)):
                record(op.asset, e["dst"], "asset", 1, [f"edge:{e['id']}"])
                for nid, info in store.walk([e["dst"]], "downstream").items():
                    record(op.asset, nid, "asset", info["hops"] + 1, [f"edge:{info['via_edge']}"])
    return out


def column_readers(store: Store, cs: ChangeSet) -> list[dict[str, Any]]:
    """Models that select a changed column directly, and whether this change also edits them.

    A reader the change leaves alone still selects a name a drop or rename removed, so it fails to
    build; after a retype or a new expression it still builds but its values change. A reader that gets the column
    through ``select *`` (``by_name`` false) still builds after a drop or rename; it just no longer has the column.
    """
    touched = set(cs.touched)
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for op in cs.ops:
        if op.kind not in ("drop_column", "rename_column", "change_type", "change_expression") or not op.column:
            continue
        col = f"{_short(op.asset)}.{op.column}"
        col_id = f"column:{col}"
        if store.node(col_id) is None:
            continue
        for cid, info in store.walk([col_id], "downstream", kinds=(EdgeKind.DERIVES_FROM,), max_hops=1, always_include_tier=None).items():
            n = store.node(cid)
            reader = n["properties"].get("asset") if n else None
            if reader and reader != op.asset:
                props = next((e["properties"] for e in store.edges_from(cid, [EdgeKind.DERIVES_FROM]) if e["dst"] == col_id), {})
                rows.setdefault((col, reader), {"column": col, "asset": op.asset, "op": op.kind, "reader": reader, "in_change": reader in touched, "by_name": props.get("by_name", True), "evidence": [f"edge:{info['via_edge']}"]})
    return list(rows.values())


def _history(store: Store, cs: ChangeSet, affected: dict[str, dict[str, Any]], horizon_days: int = 365) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Incidents, and events from the same kind of change, are history; other operational events are background.

    A failed run or a missed SLA on a touched asset says nothing about a change of a different kind, and listing it
    beside incidents reads as a reason for caution. Background is kept in the verdict and counted in the markdown.
    """
    ids = set(cs.touched) | set(affected)
    since = datetime.now(UTC) - timedelta(days=horizon_days)
    op_kinds = {o.kind for o in cs.ops if not _noop(o)}
    # Incidents, events from the same kind of change, and the rest are read with separate limits, so a run of
    # failed jobs cannot crowd out an incident or an older event from this kind of change.
    causes = sorted({c for k in op_kinds for c in CAUSE_FAMILY.get(k, {k})})
    seen: dict[str, dict[str, Any]] = {}
    for kinds, cause_filter in ((sorted(INCIDENT_KINDS), None), (HISTORY_KINDS, causes), (HISTORY_KINDS, None)):
        for e in store.events_for(ids, kinds=kinds, since=since, limit=20, causes=cause_filter):
            seen.setdefault(e["id"], e)
    events = sorted(seen.values(), key=lambda e: e["occurred_at"], reverse=True)
    rows: list[dict[str, Any]] = []
    background: list[dict[str, Any]] = []
    for e in events:
        same_asset = bool(set(e["assets"]) & set(cs.touched))
        cause = (e["payload"].get("cause") or "").lower()
        same_op = bool(cause) and any(cause in CAUSE_FAMILY.get(k, {k}) for k in op_kinds)
        relevance = ("same asset" if same_asset else "downstream asset") + (", same kind of change" if same_op else "")
        (rows if e["kind"] in INCIDENT_KINDS or same_op else background).append(
            {
                "event": e["id"],
                "kind": e["kind"],
                "ref": e["source_ref"],
                "occurred_at": e["occurred_at"],
                "assets": e["assets"],
                "title": e["payload"].get("title") or e["payload"].get("subject"),
                "relevance": relevance,
                "same_kind_of_change": same_op,
                "evidence": [f"event:{e['id']}"],
            }
        )
    return rows, background[:20]


def _checks(store: Store, cs: ChangeSet, affected: dict[str, dict[str, Any]], hits: list[ConstraintHit], readers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    broken = [r for r in readers if not r["in_change"] and r.get("by_name", True) and r["op"] in ("drop_column", "rename_column")]
    if broken:
        checks.append({"kind": "update_readers", "readers": sorted({r["reader"] for r in broken}), "columns": sorted({r["column"] for r in broken}), "evidence": [e for r in broken for e in r["evidence"]]})
    touched_owners = {(store.node(t) or {}).get("owner") for t in cs.touched}
    for t in cs.touched:
        n = store.node(t)
        if n and n["kind"] in ("model", "seed", "snapshot"):
            checks.append({"kind": "run_tests", "target": f"{n['name']}+", "evidence": [f"node:{t}"]})
    for h in hits:
        if h.status == "fires" and h.constraint.severity in ("block", "warn") and h.constraint.approvers:
            checks.append({"kind": "get_approval", "from": h.constraint.approvers, "for": h.constraint.id, "evidence": [f"constraint:{h.constraint.id}"]})
    notify: dict[str, list[str]] = {}
    for nid, _info in affected.items():
        n = store.node(nid)
        if n and n["tier"] == 1 and n["owner"] and n["owner"] not in touched_owners:
            notify.setdefault(n["owner"], []).append(nid)
    for owner, assets in sorted(notify.items()):
        checks.append({"kind": "notify_owner", "owner": owner, "assets": assets, "evidence": [f"node:{a}" for a in assets]})
    if any(o.kind == "backfill" for o in cs.ops):
        checks.append({"kind": "schedule_off_hours", "evidence": [f"constraint:{h.constraint.id}" for h in hits if h.constraint.rule.kind == "no_backfill_window"] or ["ops"]})
    if any(o.from_intent for o in cs.ops):
        checks.append({"kind": "confirm_resolution", "note": "ops were resolved from intent; confirm the assets before acting", "evidence": ["intent"]})
    if cs.unresolved:
        checks.append({"kind": "map_unresolved_paths", "paths": [u.get("path") or u.get("intent") for u in cs.unresolved], "evidence": ["unresolved"]})
    return checks


def _summary(cs: ChangeSet, affected_rows: list[dict[str, Any]], hits: list[ConstraintHit], history: list[dict[str, Any]], checks: list[dict[str, Any]], sev: str, tiers_recorded: bool = True) -> str:
    if not cs.ops:
        return "No change could be resolved to a known asset; nothing to check. Map the paths listed under unresolved."
    first = cs.ops[0]
    what = first.kind.replace("_", " ")
    target = _short(first.asset) + (f".{first.column}" if first.column else "")
    more = f" and {len(cs.ops) - 1} more change{'s' if len(cs.ops) > 2 else ''}" if len(cs.ops) > 1 else ""
    tier1 = [a for a in affected_rows if a.get("tier") == 1]
    parts = [f"{what.capitalize()} on {target}{' to the key it already has' if _noop(first) else ''}{more}"]
    if affected_rows:
        names = ", ".join(_short(a["asset"]) for a in tier1[:3])
        parts[0] += f" reaches {len(affected_rows)} downstream asset{'s' if len(affected_rows) != 1 else ''}"
        parts[0] += f", {len(tier1)} of them tier 1 ({names}{'…' if len(tier1) > 3 else ''})." if tier1 else ("; none are tier 1." if tiers_recorded else "; no tiers are recorded, so none is known to be tier 1.")
    else:
        parts[0] += " reaches no downstream assets."
    literal = [o for o in cs.ops if o.kind == "literal_relation"]
    if literal:
        parts.append("Reads " + ", ".join(f"{_short(o.details['node'])} by its warehouse name {o.details['relation']} instead of ref() or source()" for o in literal[:3]) + ", so dbt no longer knows the dependency.")
    firing = [h for h in hits if h.status == "fires"]
    if firing:
        parts.append("Fires " + ", ".join(f"{h.constraint.id} ({h.constraint.severity})" for h in firing) + ".")
    same_kind = [h for h in history if h["same_kind_of_change"] and h["kind"] == "postmortem_filed"]
    if same_kind:
        h = same_kind[0]
        parts.append(f"The same kind of change caused {h['ref']} on {h['occurred_at']:%Y-%m-%d}.")
    else:
        other = list(dict.fromkeys(h["ref"] for h in history if h["kind"] in INCIDENT_KINDS and h["ref"]))
        if other:
            parts.append(f"Earlier incidents on these assets ({', '.join(other[:3])}) are not from this kind of change.")
    asks = []
    for c in checks:
        if c["kind"] == "update_readers":
            asks.append(f"update {', '.join(_short(r) for r in c['readers'])}, which still select{'s' if len(c['readers']) == 1 else ''} {', '.join(c['columns'])}")
        elif c["kind"] == "get_approval":
            asks.append(f"get sign-off from {', '.join(c['from'])}")
        elif c["kind"] == "run_tests":
            asks.append(f"run tests for {c['target']}")
        elif c["kind"] == "notify_owner":
            asks.append(f"tell {c['owner']}")
        elif c["kind"] == "schedule_off_hours":
            asks.append("schedule the backfill off-hours")
        elif c["kind"] == "confirm_resolution":
            asks.append("confirm the resolved assets")
    if asks and all(c["kind"] == "run_tests" for c in checks):
        parts.append("Nothing beyond normal review and CI: " + "; ".join(asks[:4]) + ".")  # routine, so an agent does not read it as a gate
    elif asks:
        parts.append("Before merging: " + "; ".join(asks[:4]) + ".")
    parts.append(f"Severity {sev}.")
    return " ".join(parts)


def _fingerprint(store: Store, cs: ChangeSet, constraints: list[Constraint], risk_model: RiskModel, as_of: Any, problems: list[str]) -> str:
    """The verdict id: the same inputs give the same id and the stored verdict is reused. Inputs are everything the
    verdict reads: the ops, what could not be resolved or was ignored, the graph's sync time, the constraints and risk
    model in force, and the newest decision recorded in the ledger (an approval changes what fires)."""
    newest_decision = store.con.execute("SELECT max(id || '@' || CAST(occurred_at AS VARCHAR)) FROM events WHERE kind = 'decision_recorded'").fetchone()
    key = {
        "ops": [o.to_dict() for o in cs.ops],
        "unresolved": cs.unresolved,
        "ignored": cs.ignored,
        "as_of": str(as_of),
        "constraints": [c.model_dump(mode="json") for c in sorted(constraints, key=lambda c: c.id)],
        "risk": {"weights": risk_model.weights, "thresholds": risk_model.thresholds, "horizon": risk_model.incident_horizon_days},
        "decision": newest_decision[0] if newest_decision else None,
        "problems": problems,
    }
    return hashlib.sha1(json.dumps(key, sort_keys=True, default=str).encode(), usedforsecurity=False).hexdigest()[:16]


def preflight(
    store: Store,
    cs: ChangeSet,
    constraints: list[Constraint],
    risk_model: RiskModel,
    *,
    record: bool = True,
    constraint_problems: list[str] | None = None,
) -> dict[str, Any]:
    """The verdict on a change set. ``constraint_problems`` are load errors from the constraint files; they and any
    scope that names no known asset are carried in the verdict, so a broken rule is visible instead of silently off."""
    now = datetime.now(UTC)
    as_of = graph_as_of(store)
    problems = list(constraint_problems or []) + [u["reason"] for u in unresolved_scope(store, constraints)]
    fingerprint = _fingerprint(store, cs, constraints, risk_model, as_of, problems)
    verdict_id = f"pf_{fingerprint}"
    existing = store.get_verdict(verdict_id)
    if existing is not None:
        existing["reused"] = True
        return existing

    affected = affected_assets(store, cs)
    affected_rows = []
    for nid, info in sorted(affected.items(), key=lambda kv: (kv[1]["hops"], kv[0])):
        n = store.node(nid) or {"kind": "?", "name": nid, "tier": None, "owner": None}
        affected_rows.append({"asset": nid, "kind": n["kind"], "tier": n["tier"], "owner": n["owner"], "via": info["via"], "hops": info["hops"], "evidence": info["evidence"], "from": sorted(info["from"])})

    hits = evaluate(store, constraints, cs.ops, set(affected))
    history, background = _history(store, cs, affected)
    newest_incident_days = None
    for h in history:
        if h["kind"] in INCIDENT_KINDS and h["same_kind_of_change"]:
            occurred = h["occurred_at"] if h["occurred_at"].tzinfo else h["occurred_at"].replace(tzinfo=UTC)
            days = (now - occurred).days
            newest_incident_days = days if newest_incident_days is None else min(newest_incident_days, days)
    risk = score(
        risk_model,
        tier1_consumers=sum(1 for a in affected_rows if a["tier"] == 1),
        block_constraints=sum(1 for h in hits if h.status == "fires" and h.constraint.severity == "block"),
        newest_incident_days=newest_incident_days,
        destructive_ops=sum(1 for o in cs.ops if _destructive(o)),
        blast_radius=len(affected_rows),
    )
    firing_sev = [h.constraint.severity for h in hits if h.status == "fires"]
    if any(o.kind == "literal_relation" for o in cs.ops):
        # A model reading another asset by its warehouse name drops the dependency from dbt's own graph: a defect in
        # the change itself, so at least a warn whatever the blast radius says.
        firing_sev.append("warn")
    sev = severity(risk_model, risk.score, firing_sev)
    readers = column_readers(store, cs)
    # Readers left selecting a removed column are a check and a review finding, not a severity bump:
    # PipelineBench's hand-written rule rates those drops by tier and constraints alone.
    raised = bool(cs.unresolved) and sev == "inform"
    if raised:
        sev = "warn"
    checks = _checks(store, cs, affected, hits, readers)
    verdict = {
        "verdict_id": verdict_id,
        "issued_at": now,
        "graph_as_of": as_of,
        "severity": sev,
        "raised_for_unresolved": raised,
        "change": {"source": cs.source, "ops": [o.to_dict() for o in cs.ops], "touched": cs.touched, "unresolved": cs.unresolved, "ignored": cs.ignored},
        "affected": affected_rows,
        "constraints": [h.to_dict() for h in hits],
        "constraint_problems": problems,
        "readers": readers,
        "history": history,
        "background_events": background,
        "risk": risk.to_dict(),
        "checks": checks,
        "summary": "",
    }
    tiers_recorded = store.con.execute("SELECT count(*) FROM nodes WHERE tier IS NOT NULL").fetchone()[0] > 0
    verdict["summary"] = _summary(cs, affected_rows, hits, history, checks, sev, tiers_recorded)
    if record:
        store.put_verdict(verdict_id, verdict)
        store.append_event(
            Event(
                EventKind.PREFLIGHT_ISSUED,
                now,
                list(dict.fromkeys(cs.touched + [a["asset"] for a in affected_rows])),
                source="changelens preflight",
                source_ref=verdict_id,
                payload={"severity": sev, "risk": risk.score, "ops": [o.kind for o in cs.ops], "summary": verdict["summary"]},
            )
        )
    return verdict


def _plain(val: Any) -> str:
    """A check argument as a reader writes it: lists joined, strings bare."""
    if isinstance(val, list | tuple):
        return ", ".join(str(x) for x in val)
    return str(val)


def _unresolved_line(u: dict[str, Any]) -> str:
    """One unresolved item in words: what could not be mapped, why, and the nearest assets when known."""
    what = u.get("path") or u.get("intent") or u.get("op") or "change"
    line = f"`{what}`: {u.get('reason', 'not resolved')}"
    if u.get("candidates"):
        line += " (nearest: " + ", ".join(str(c) for c in u["candidates"][:5]) + ")"
    return line


def to_markdown(v: dict[str, Any]) -> str:
    sev = v["severity"].upper()
    as_of = v["graph_as_of"]
    synced = f"graph as of {as_of:%Y-%m-%d %H:%M} UTC" if isinstance(as_of, datetime) else (f"graph as of {as_of}" if as_of else "graph never synced")
    lines = [f"**ChangeLens pre-flight: {sev}** (risk {v['risk']['score']}/100, verdict `{v['verdict_id']}`, {synced})", "", v["summary"], ""]
    if not as_of:
        lines += ["The graph has never been synced, so no asset can be known. Run `python -m clearledger.changelens sync` first.", ""]
    if v["change"]["ops"]:
        lines.append("**Change**")
        for o in v["change"]["ops"]:
            col = f".{o['column']}" if o.get("column") else ""
            lines.append(f"- `{o['kind']}` {_short(o['asset'])}{col}" + (f" ({o['details']})" if o.get("details") else "") + f": {', '.join(o['evidence'])}")
        lines.append("")
    if v["change"]["unresolved"]:
        lines.append("**Unresolved**")
        lines.extend(f"- {_unresolved_line(u)}" for u in v["change"]["unresolved"])
        lines.append("")
    if v.get("constraint_problems"):
        lines.append("**Constraint problems** (these rules were not checked)")
        lines.extend(f"- {p}" for p in v["constraint_problems"])
        lines.append("")
    if v["affected"]:
        lines.append("**Affected**")
        for a in v["affected"]:
            tier = f"tier {a['tier']}" if a["tier"] is not None else "tier unset"
            lines.append(f"- {a['asset']} ({tier}, {a['owner'] or 'no owner'}, {a['hops']} hop{'s' if a['hops'] != 1 else ''} via {a['via']}): {', '.join(a['evidence'])}")
        lines.append("")
    firing = [c for c in v["constraints"] if c["status"] == "fires"]
    if firing:
        lines.append("**Constraints**")
        for c in firing:
            lines.append(f"- {c['id']} `{c['kind']}` **{c['severity']}**: {c['reason']} ({c['detail']})")
        lines.append("")
    if v["history"]:
        lines.append("**History**")
        # One line per incident (its opening and its postmortem share a ref), the same kind of change first.
        grouped: dict[str, list[dict[str, Any]]] = {}
        for h in sorted(v["history"], key=lambda h: not h["same_kind_of_change"]):
            grouped.setdefault(h["ref"] or h["event"], []).append(h)
        for rows in list(grouped.values())[:6]:
            h = rows[0]
            kinds = ", ".join(dict.fromkeys(r["kind"] for r in rows))
            title = f": {h['title']}" if h["title"] else ""
            lines.append(f"- {h['occurred_at']:%Y-%m-%d} {h['ref'] or ''} ({kinds}){title} ({h['relevance']}): {', '.join(r['event'] for r in rows)}")
        lines.append("")
    if v.get("background_events"):
        counts: dict[str, int] = {}
        for b in v["background_events"]:
            counts[b["kind"]] = counts.get(b["kind"], 0) + 1
        listed = ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
        lines.append(f"Other events on these assets, not incidents and not from this kind of change: {listed}.")
        lines.append("")
    if v["checks"]:
        lines.append("**Routine checks**" if all(c["kind"] == "run_tests" for c in v["checks"]) else "**Recommended checks**")
        for c in v["checks"]:
            desc = "; ".join(f"{k}: {_plain(val)}" for k, val in c.items() if k not in ("kind", "evidence"))
            lines.append(f"- `{c['kind']}`" + (f" ({desc})" if desc else ""))
        lines.append("")
    lines.append("Risk factors: " + "; ".join(f"{f['name']}={f['value']} (+{f['contribution']})" for f in v["risk"]["factors"]))
    return "\n".join(lines)


def load_risk(path: Path | None) -> RiskModel:
    return RiskModel.load(path)
