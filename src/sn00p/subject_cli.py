"""Non-interactive commands for working with a saved subject."""

import asyncio
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer
from keyring.errors import KeyringError
from typer.core import TyperCommand

try:
    from typer._click.exceptions import UsageError
except ImportError:
    from click.exceptions import UsageError

from sn00p import engine, store
from sn00p.config import Config
from sn00p.findings import is_infrastructure
from sn00p.leads import leads_for
from sn00p.models import Fact, RunRecord, Subject
from sn00p.paths import default_cases_dir
from sn00p.proxy import ProxySettings
from sn00p.scoring import score_finding

app = typer.Typer(help="Work with saved subjects without opening the workspace.")
JsonOutput = Annotated[bool, typer.Option("--json", help="Write JSON to stdout.")]


def _json(payload: dict) -> None:
    typer.echo(json.dumps(payload, default=datetime.isoformat))


class _SubjectCommand(TyperCommand):
    def parse_args(self, ctx: typer.Context, args: list[str]) -> list[str]:
        # Keep argument errors machine-readable too. After --, --json is a literal value.
        json_output = "--json" in (args[:args.index("--")] if "--" in args else args)
        try:
            return super().parse_args(ctx, args)
        except UsageError as error:
            if json_output:
                _json({"error": error.format_message()})
                raise typer.Exit(2) from None
            raise

    def invoke(self, ctx: typer.Context):
        try:
            return super().invoke(ctx)
        except (KeyboardInterrupt, asyncio.CancelledError):
            message, code = "Interrupted.", 130
        except (OSError, ValueError, KeyringError) as error:
            message, code = str(error), 1
        except (KeyError, TypeError):
            message, code = "Could not read subject data. Check subject.json.", 1

        if ctx.params.get("json_output"):
            _json({"error": message})
        else:
            typer.echo(message, err=True)
        raise typer.Exit(code)


def _cases_dir() -> Path:
    return (Config.load().cases_dir or default_cases_dir()).absolute()


def _run(directory: Path, fact: Fact, config: Config) -> RunRecord:
    options = engine.EngineOptions(None, None, set(), ProxySettings(config.proxy), config.concurrency)
    return asyncio.run(engine.run_fact(directory, fact.id, options, lambda _: None))


def _added(fact: Fact, run: RunRecord | None, json_output: bool) -> None:
    if json_output:
        _json({"fact": asdict(fact), "run": asdict(run) if run is not None else None})
        return
    typer.echo(f"Added {fact.kind} {fact.value} ({fact.id}).")
    if run is not None:
        for status in run.statuses:
            detail = f" ({status.message})" if status.message else ""
            typer.echo(f"{status.tool}: {status.state}{detail}")


def _findings(subject: Subject) -> list[dict]:
    findings = []
    for finding in subject.findings:
        match = None if is_infrastructure(finding) else score_finding(finding, subject)
        findings.append({
            **store._finding_dict(finding),
            "level": match.level if match else None,
            "reasons": match.reasons if match else [],
            "evidence": match.evidence if match else [],
            "verdict": subject.verdicts.get(finding.id, "unreviewed"),
        })
    return findings


@app.command("new", cls=_SubjectCommand)
def new_subject(label: str, json_output: JsonOutput = False) -> None:
    """Create a subject and print its folder."""
    label = label.strip()
    if not label:
        raise ValueError("Enter a subject label.")
    _, directory = store.create_subject(label, _cases_dir())
    if json_output:
        _json({"dir": str(directory)})
    else:
        typer.echo(str(directory))


@app.command("list", cls=_SubjectCommand)
def list_subjects(json_output: JsonOutput = False) -> None:
    """List saved subjects."""
    subjects = store.list_subjects(_cases_dir())
    if json_output:
        _json({"subjects": [{**asdict(subject), "dir": str(subject.dir)} for subject in subjects]})
        return
    if not subjects:
        typer.echo("No saved subjects. Use sn00p subject new to create one.")
    for subject in subjects:
        typer.echo(f"{subject.label} ({subject.fact_count} facts, {subject.finding_count} findings)  {subject.dir}")


@app.command("show", cls=_SubjectCommand)
def show_subject(dir: Path, json_output: JsonOutput = False) -> None:
    """Show facts, findings, leads, and runs."""
    subject = store.load_subject(dir)
    findings = _findings(subject)
    leads = leads_for(subject)
    if json_output:
        _json({
            "dir": str(dir.absolute()), "id": subject.id, "label": subject.label,
            "active": subject.active, "created_at": subject.created_at, "schema_version": subject.schema_version,
            "facts": [asdict(fact) for fact in subject.facts], "findings": findings,
            "leads": [asdict(lead) for lead in leads], "runs": [asdict(run) for run in subject.runs],
        })
        return
    typer.echo(f"{subject.label} (active {'on' if subject.active else 'off'})")
    typer.echo(f"Facts ({len(subject.facts)})")
    for fact in subject.facts:
        typer.echo(f"  {fact.id}  {fact.kind}  {fact.value}")
    typer.echo(f"Findings ({len(findings)})")
    for finding in findings:
        match = ", ".join(finding["reasons"]) or "infrastructure"
        level = f"{finding['level']}: " if finding["level"] else ""
        typer.echo(f"  {finding['id']}  {finding['value']}  {finding['verdict']} ({level}{match})")
    typer.echo(f"Leads ({len(leads)})")
    for lead in leads:
        typer.echo(f"  {lead.kind}  {lead.value}  from {lead.from_finding} ({lead.from_level})")
    typer.echo(f"Runs ({len(subject.runs)})")
    for run in subject.runs:
        statuses = ", ".join(f"{status.tool} {status.state}" for status in run.statuses) or "no tools"
        typer.echo(f"  {run.id}  fact {run.fact_id}  {statuses}")


@app.command("delete", cls=_SubjectCommand)
def delete_subject(
    dir: Path,
    yes: Annotated[bool, typer.Option("--yes", help="Skip the confirmation.")] = False,
    permanent: Annotated[bool, typer.Option("--permanent", help="Delete for good if trash is unavailable.")] = False,
    json_output: JsonOutput = False,
) -> None:
    """Move a saved subject to the trash."""
    if json_output and not yes:
        raise ValueError("Pass --yes to confirm deletion with --json.")
    directory = dir.resolve()
    subject = None
    if not yes:
        subject = store.subject_for_deletion(directory)
        prompt = subject.deletion_prompt()
        if permanent:
            prompt += " If trash is unavailable, it will be deleted for good."
        if not typer.confirm(prompt, default=False):
            return
    try:
        method = store.delete_subject(directory, permanent=permanent, expected_id=subject.id if subject else None)
    except store.TrashUnavailableError as error:
        raise ValueError(f"{error} Use --permanent to delete it for good.") from error
    if json_output:
        _json({"deleted": str(directory), "method": method})
    else:
        typer.echo(f"Moved to the trash: {directory}" if method == "trash" else f"Deleted: {directory}")


@app.command("add-fact", cls=_SubjectCommand)
def add_fact(
    dir: Path, kind: str, value: str, no_run: Annotated[bool, typer.Option("--no-run")] = False,
    json_output: JsonOutput = False,
) -> None:
    """Save a fact and run its installed tools."""
    config = Config.load() if not no_run else None
    fact = engine.add_fact(dir, kind, value)
    _added(fact, _run(dir, fact, config) if config is not None else None, json_output)


@app.command("remove-fact", cls=_SubjectCommand)
def remove_fact(dir: Path, fact_id: str, json_output: JsonOutput = False) -> None:
    """Remove a fact and recalculate matches."""
    engine.remove_fact(dir, fact_id, missing_ok=False)
    if json_output:
        _json({"removed_fact_id": fact_id})
    else:
        typer.echo(f"Removed fact {fact_id}.")


@app.command("verdict", cls=_SubjectCommand)
def verdict(dir: Path, finding_id: str, verdict: str, json_output: JsonOutput = False) -> None:
    """Set a verdict to confirmed, rejected, or unreviewed."""
    engine.set_verdict(dir, finding_id, verdict)
    if json_output:
        _json({"finding_id": finding_id, "verdict": verdict})
    else:
        typer.echo(f"Marked {finding_id} {verdict}.")


@app.command("leads", cls=_SubjectCommand)
def list_leads(dir: Path, json_output: JsonOutput = False) -> None:
    """List leads and the findings they came from."""
    leads = leads_for(store.load_subject(dir))
    if json_output:
        _json({"leads": [asdict(lead) for lead in leads]})
        return
    if not leads:
        typer.echo("No leads.")
    for lead in leads:
        typer.echo(f"{lead.kind}  {lead.value}  from {lead.from_finding} ({lead.from_level})")


@app.command("add-lead", cls=_SubjectCommand)
def add_lead(dir: Path, lead_kind: str, lead_value: str, json_output: JsonOutput = False) -> None:
    """Add a listed lead as a fact and run its installed tools."""
    leads = leads_for(store.load_subject(dir))
    lead = next((item for item in leads if (item.kind, item.value) == (lead_kind, lead_value)), None)
    if lead is None:
        raise ValueError("Lead not found. Use sn00p subject leads to see available leads.")
    config = Config.load()
    fact = store.add_lead(dir, lead)
    _added(fact, _run(dir, fact, config), json_output)


@app.command("active", cls=_SubjectCommand)
def set_active(dir: Path, state: str, json_output: JsonOutput = False) -> None:
    """Turn active checks on or off for future runs."""
    if state not in {"on", "off"}:
        raise ValueError("Choose on or off.")
    active = state == "on"
    store.update_subject(dir, lambda subject: setattr(subject, "active", active))
    if active:
        typer.echo(engine.ACTIVE_WARNING, err=True)
    if json_output:
        _json({"active": active})
    else:
        typer.echo(f"Active mode is {state}.")


@app.command("report", cls=_SubjectCommand)
def report(dir: Path, json_output: JsonOutput = False) -> None:
    """Rewrite the HTML, Markdown, and JSON reports."""
    paths = engine.rewrite_reports(dir.absolute())
    if json_output:
        _json({"paths": {format: str(path) for format, path in paths.items()}})
    else:
        for path in paths.values():
            typer.echo(str(path))
