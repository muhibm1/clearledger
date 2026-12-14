"""The ``changelens`` command, cut down to the two commands this project runs: sync and preflight.

Run it from the repository root as ``python -m clearledger.changelens sync`` and
``python -m clearledger.changelens preflight --intent "<the change, in words>"``.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from .adapters.dbt import ManifestNotFoundError
from .config import load_config
from .constraints import load_constraints
from .store import Store
from .sync import run_sync

app = typer.Typer(help="Lineage, owners, rules and incident history for this warehouse, checked before a change lands.", no_args_is_help=True)
console = Console()


def _json(obj) -> str:
    return json.dumps(obj, indent=2, default=lambda o: o.isoformat() if isinstance(o, datetime) else str(o))


def _scope(cfg) -> list[str]:
    roots = []
    a = cfg.adapters
    if a.git and a.git.paths:
        roots += a.git.paths
    if a.dbt:
        roots.append(a.dbt.project)
    if a.airflow:
        roots.append(a.airflow.dags)
    return roots


def _ignore(cfg) -> list[str]:
    if not (cfg.adapters.dbt or cfg.adapters.airflow):
        return ["*"]  # no platform adapter: no file here defines an asset, so none is an unmapped platform change
    out = []
    if cfg.constraints:
        out.append(cfg.constraints)
    if cfg.adapters.incidents:
        out.append(cfg.adapters.incidents.dir)
    if cfg.adapters.dbt:
        out.append(cfg.adapters.dbt.project.rstrip("/") + "/target")  # dbt's build output, not a change to the platform
    runs = cfg.adapters.runs
    if runs:  # run history ChangeLens reads is an observation of the platform, not a change to it
        out += [p for p in (runs.airflow, runs.iceberg) if p]
        out += runs.dbt  # globs, matched as globs
    return out


def _open(config: Path | None):
    cfg = load_config(config)
    store = Store(cfg.path(cfg.db))
    return cfg, store


@app.command()
def sync(
    adapters: list[str] = typer.Argument(None, help="Subset of adapters to run (dbt, airflow, git, incidents, runs)."),
    config: Path | None = typer.Option(None, "--config", "-c"),
    force: bool = typer.Option(False, "--force", help="Re-read sources even when unchanged."),
):
    """Pull the asset graph and ledger from the configured sources."""
    cfg, store = _open(config)
    try:
        results = run_sync(cfg, store, only=adapters or None, force=force)
    except ManifestNotFoundError as e:
        console.print(
            f"[red]dbt manifest not found: {escape(str(e.manifest_path))}. Build it with: dbt parse --project-dir {escape(str(e.project_dir))}[/]",
            soft_wrap=True,
        )
        raise typer.Exit(1) from None
    t = Table("adapter", "nodes", "edges", "events", "status")
    for r in results:
        t.add_row(r.adapter, str(r.nodes), str(r.edges), str(r.events), "unchanged" if r.skipped else "synced")
    console.print(t)
    for r in results:
        for note in r.notes:
            console.print(f"[yellow]{r.adapter}[/]: {note}")
    c = store.counts()
    console.print(f"graph: {c['nodes']} nodes, {c['edges']} edges, {c['provenance']} provenance rows, {c['events']} events")


@app.command()
def preflight(
    base_ref: str | None = typer.Option(None, "--git", help="Diff the working tree against this ref, e.g. main or HEAD~1."),
    paths: list[str] | None = typer.Option(None, "--path", help="Paths you intend to change."),
    intent: str | None = typer.Option(None, "--intent", help="A sentence describing the change."),
    ops_file: Path | None = typer.Option(None, "--ops", help="JSON file with explicit ops [{kind, asset, column?, details?}]."),
    fmt: str = typer.Option("text", "--format", help="text | json | markdown"),
    no_record: bool = typer.Option(False, "--no-record", help="Do not write the verdict to the ledger."),
    config: Path | None = typer.Option(None, "--config", "-c"),
):
    """Check a proposed change before making it. Every claim in the verdict carries evidence ids."""
    from .changes import collect_changes
    from .verdict import load_risk, to_markdown
    from .verdict import preflight as run_preflight

    cfg, store = _open(config)
    constraints, problems = load_constraints(cfg.path(cfg.constraints)) if cfg.constraints else ([], [])
    ops = json.loads(ops_file.read_text()) if ops_file else None
    if not any([base_ref, paths, intent, ops]):
        console.print("[red]Give me something to check:[/] --git <ref>, --path <file>, --intent '<sentence>' or --ops <file>.")
        raise typer.Exit(2)
    cs = collect_changes(store, cfg.root, base_ref=base_ref, paths=paths, intent=intent, ops=ops, scope=_scope(cfg), ignore=_ignore(cfg))
    v = run_preflight(store, cs, constraints, load_risk(cfg.path(cfg.risk) if cfg.risk else None), record=not no_record, constraint_problems=problems)
    if fmt == "json":
        typer.echo(_json(v))
    elif fmt == "markdown":
        typer.echo(to_markdown(v))
    else:
        _print_verdict(v)
    for p in problems:
        console.print(f"[yellow]constraint file problem:[/] {p}")


def _print_verdict(v: dict) -> None:
    colour = {"inform": "green", "warn": "yellow", "block": "red"}[v["severity"]]
    console.print(f"[bold {colour}]{v['severity'].upper()}[/]  risk {v['risk']['score']}/100  {v['verdict_id']}  graph as of {v['graph_as_of']}" + ("  (reused)" if v.get("reused") else ""))
    if not v["graph_as_of"]:
        console.print("[yellow]the graph has never been synced; run `python -m clearledger.changelens sync` first[/]")
    console.print(v["summary"])
    if v["change"]["ops"]:
        console.print("[bold]change[/]")
        for o in v["change"]["ops"]:
            col = f".{o['column']}" if o.get("column") else ""
            flag = "  [dim](from intent)[/]" if o.get("from_intent") else ""
            console.print(f"  {o['kind']:<18} {o['asset']}{col} {escape(str(o.get('details') or ''))}{flag}")
    if v["change"]["unresolved"]:
        console.print("[bold yellow]unresolved[/]")
        for u in v["change"]["unresolved"]:
            console.print(f"  {escape(str(u))}")
    if v["affected"]:
        console.print(f"[bold]affected[/] ({len(v['affected'])})")
        for a in v["affected"][:12]:
            t = f"tier {a['tier']}" if a["tier"] is not None else "tier unset"
            name = f"[red]{a['asset']}[/red]" if a["tier"] == 1 else a["asset"]
            console.print(f"  {name} {t}, {a['owner'] or 'no owner'}, {a['hops']} hop{'s' if a['hops'] != 1 else ''} via {a['via']}  {escape('[' + ', '.join(a['evidence']) + ']')}")
        if len(v["affected"]) > 12:
            console.print(f"  … {len(v['affected']) - 12} more")
    fired = [c for c in v["constraints"] if c["status"] == "fires"]
    if fired:
        console.print("[bold]constraints[/]")
        for c in fired:
            console.print(f"  [{'red' if c['severity'] == 'block' else 'yellow'}]{c['id']}[/] {c['kind']} ({c['severity']}): {escape(c['detail'])}")
    if v["history"]:
        console.print("[bold]history[/]")
        for h in v["history"][:5]:
            console.print(f"  {h['occurred_at']:%Y-%m-%d} {h['kind']:<17} {h['ref'] or '':<9} {h['title'] or ''}  ({h['relevance']})  {escape('[' + h['event'] + ']')}")
    if v["checks"]:
        console.print("[bold]checks[/]")
        for c in v["checks"]:
            rest = {k: val for k, val in c.items() if k not in ("kind", "evidence")}
            console.print(f"  {c['kind']:<22} {escape(str(rest))}")
    console.print("[dim]risk: " + "; ".join(f"{f['name']}={f['value']} (+{f['contribution']})" for f in v["risk"]["factors"]) + "[/]")
