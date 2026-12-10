import sys
import asyncio
import json
import os
import re
import signal
import threading
import webbrowser
from dataclasses import asdict
from importlib.resources import files
from itertools import islice
from pathlib import Path
from shlex import quote
from typing import Annotated
from urllib.parse import urlsplit

import typer
from keyring.errors import KeyringError
from rich.console import Console
from rich.table import Table
from rich.text import Text
from typer.core import TyperGroup

from sn00p import __version__, engine, updates
from sn00p.catalogue.framework import _decode, load_framework
from sn00p.catalogue.launcher import LinkFilters, links_for
from sn00p.catalogue.overlay import load_overlay
from sn00p.config import Config, api_key_names, delete_api_key, get_api_key, set_api_key, update_setting
from sn00p.detect import detect
from sn00p.leads import leads_for
from sn00p.models import LauncherLink, Subject, Target
from sn00p.paths import default_cases_dir
from sn00p.proxy import ProxySettings, parse_proxy
from sn00p.report.render import available_credits, credits_for
from sn00p.findings import INFRASTRUCTURE_LABELS, is_infrastructure
from sn00p.scoring import _LEVEL_ORDER, score_finding
from sn00p.store import create_subject, load_subject
from sn00p.subject_cli import app as subject_app
from sn00p.tools.commands import app as tools_app
from sn00p.tools.installer import install
from sn00p.tools.manifest import ToolManifest
from sn00p.tools.runner import RunEvent
from sn00p.update_cli import update

_TARGET_COMMAND = "_target"


class _Sn00pGroup(TyperGroup):
    def parse_args(self, ctx: typer.Context, args: list[str]) -> list[str]:
        if args and args[0] not in {"--help", "--version", "--show-completion", "--install-completion"}:
            if args[0] not in self.commands or args[0] == _TARGET_COMMAND:
                args = [_TARGET_COMMAND, *args]
        return super().parse_args(ctx, args)




def _tolerate_unencodable_output() -> None:
    # A legacy console code page or a redirected pipe (e.g. cp1252 on Windows) can't encode
    # symbols like ✓. Print a replacement character instead of crashing after a long run.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="replace")
            except (ValueError, OSError):
                pass


_tolerate_unencodable_output()

app = typer.Typer(cls=_Sn00pGroup, subcommand_metavar="TARGET [OPTIONS] | COMMAND [ARGS]...")
config_app = typer.Typer(help="Manage local settings and API credentials.")
app.add_typer(config_app, name="config")
app.add_typer(tools_app, name="tools")
app.add_typer(subject_app, name="subject")
app.command("update")(update)


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"sn00p {__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: Annotated[bool, typer.Option("--version", callback=_show_version, is_eager=True)] = False,
) -> None:
    """Launch OSINT resources for a target."""
    if ctx.invoked_subcommand is None:
        tui_command()


@app.command("tui")
def tui_command(
    web: Annotated[bool, typer.Option("--web")] = False,
    subject: Annotated[Path | None, typer.Option("--subject")] = None,
) -> None:
    """Open the subject workspace."""
    from sn00p.tui import run_tui

    run_tui(subject_dir=subject, web=web)


def _names(csv: str) -> set[str]:
    return {item.strip() for item in csv.split(",") if item.strip()}


def _print_tool_event(console: Console, event: RunEvent) -> None:
    if event.status is None:
        return
    status = event.status
    symbol = {"ok": "✓", "skipped": "–", "unavailable": "–"}.get(status.state, "✗")
    detail = f" · {status.message}" if status.message else ""
    console.print(Text(f"{symbol} {status.tool} · {status.state.replace('_', ' ')}{detail}"))


def _print_findings(console: Console, subject: Subject, subject_dir: Path) -> None:
    infrastructure: dict[str, int] = {}
    for finding in subject.findings:
        if is_infrastructure(finding):
            infrastructure[finding.kind] = infrastructure.get(finding.kind, 0) + 1
    findings = [
        (finding, score_finding(finding, subject), subject.verdicts.get(finding.id, "unreviewed"))
        for finding in subject.findings
        if not is_infrastructure(finding) and subject.verdicts.get(finding.id) != "rejected"
    ]
    if infrastructure:
        counts = ", ".join(f"{count:,} {INFRASTRUCTURE_LABELS.get(kind, kind)}" for kind, count in infrastructure.items())
        console.print(f"Infrastructure: {counts} (listed in the report)")
    if not findings:
        if not infrastructure:
            console.print("No findings.")
        return
    findings.sort(key=lambda row: (row[2] != "confirmed", _LEVEL_ORDER[row[1].level]))
    table = Table(title="Findings", title_justify="left", box=None, pad_edge=False)
    table.add_column("finding", overflow="fold")
    table.add_column("match", no_wrap=True)
    table.add_column("reasons")
    table.add_column("verdict")
    dots = {"strong": "●●●", "possible": "●●○", "unverified": "●○○"}
    for finding, match, verdict in findings:
        table.add_row(Text(finding.value), f"{dots[match.level]} {match.level}",
                      Text(", ".join(match.reasons)), verdict)
    console.print(table)

    leads = leads_for(subject)
    if leads:
        console.print("Leads")
    directory = str(subject_dir)
    escape = "`" if os.name == "nt" else "\\"
    special = '`$"' if os.name == "nt" else '\\`$"'
    directory = "".join(escape + char if char in special else char for char in directory)
    for lead in leads:
        value = lead.value
        separator = "-- " if value.startswith("-") else ""
        if not re.fullmatch(r"[A-Za-z0-9_+.-][A-Za-z0-9_@+.-]*", value):
            if os.name == "nt":
                value = "'" + value.replace("'", "''") + "'"
            else:
                value = quote(value)
        console.print(Text(f'  sn00p --subject "{directory}" {separator}{value}'), soft_wrap=True)


def _print_subject_links(console: Console, target: Target, filters: LinkFilters, open_count: int) -> None:
    snapshot = files("sn00p.catalogue").joinpath("data", "arf.snapshot.json")
    catalogue = _decode(snapshot.read_bytes())
    overlay = load_overlay()
    links = links_for(target, catalogue, overlay, filters)
    report_links = links_for(target, catalogue, overlay, LinkFilters()) if filters != LinkFilters() else links
    filled = [link for link in links if link.filled]
    _print_links((filled or links)[:10], show_all=True, console=console)
    console.print(f"see report for all {len(report_links)} links")
    for link in islice((link for link in filled if link.opsec != "active"), open_count):
        webbrowser.open(link.url, new=2)


async def _run_one_shot(
    subject_dir: Path, fact_id: str, opts: engine.EngineOptions, console: Console, *,
    yes: bool, formats: set[str] | None,
) -> None:
    def install_missing(manifests: list[ToolManifest]) -> bool:
        names = ", ".join(tool.name for tool in manifests)
        if not yes and not (
            typer.get_text_stream("stdin").isatty()
            and typer.confirm(f"{len(manifests)} tools needed ({names}). Install now?", default=True)
        ):
            return False
        for tool in manifests:
            result = install(tool, proxy=opts.proxy, progress=typer.echo)
            typer.echo(f"{tool.name}: {result.message}", err=not result.ok)
        return True

    # asyncio.run cancels its task on Ctrl+C starting in Python 3.11.
    # Install our own handler so the runner gets the same cleanup on 3.10.
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    previous = None
    if threading.current_thread() is threading.main_thread() and task is not None:
        previous = signal.signal(signal.SIGINT, lambda *_: loop.call_soon_threadsafe(task.cancel))
    try:
        with console.status("Running tools…") as progress:
            def show(event: RunEvent) -> None:
                if event.phase == "start":
                    progress.update(Text(f"Running {event.tool}…"))
                _print_tool_event(console, event)

            await engine._run_fact(subject_dir, fact_id, opts, show, formats=formats, install_missing=install_missing)
    finally:
        if previous is not None:
            signal.signal(signal.SIGINT, previous)


@app.command(_TARGET_COMMAND, hidden=True)
def one_shot(
    target: str,
    forced: Annotated[str | None, typer.Option("--type")] = None,
    region: Annotated[str | None, typer.Option("--region")] = None,
    only: Annotated[str | None, typer.Option("--only")] = None,
    skip: Annotated[str, typer.Option("--skip")] = "",
    active: Annotated[bool, typer.Option("--active")] = False,
    proxy_url: Annotated[str | None, typer.Option("--proxy")] = None,
    open_count: Annotated[int, typer.Option("--open", min=0)] = 0,
    free: Annotated[bool, typer.Option("--free")] = False,
    no_signup: Annotated[bool, typer.Option("--no-signup")] = False,
    show_all: Annotated[bool, typer.Option("--all")] = False,
    out: Annotated[Path | None, typer.Option("--out")] = None,
    format_csv: Annotated[str | None, typer.Option("--format")] = None,
    yes: Annotated[bool, typer.Option("--yes")] = False,
    subject: Annotated[Path | None, typer.Option("--subject")] = None,
) -> None:
    """Run tools for one fact and save a subject."""
    console = Console()
    interrupted = False
    try:
        detected = detect(target, forced, region)
        if not detected.value:
            raise ValueError("target must not be empty")
        formats = None if format_csv is None else _names(format_csv)
        if formats is not None and (not formats or formats - engine._REPORT_FORMATS):
            raise ValueError("--format must contain html, json, or md")
        config = Config.load()
        proxy = parse_proxy(proxy_url) if proxy_url is not None else ProxySettings(config.proxy)
        opts = engine.EngineOptions(True if active else None, None if only is None else _names(only), _names(skip), proxy, config.concurrency)
        if active:
            typer.echo(engine.ACTIVE_WARNING, err=True)
        if subject is None:
            _, subject_dir = create_subject(detected.value, out or config.cases_dir or default_cases_dir())
        else:
            subject_dir = subject
        subject_dir = subject_dir.absolute()
        fact = engine._add_fact(subject_dir, detected.kind, detected.value, region, formats=formats)
        if detected.hint:
            typer.echo(f"Guessed {detected.kind}. {detected.hint}.", err=True)
        try:
            asyncio.run(_run_one_shot(subject_dir, fact.id, opts, console, yes=yes, formats=formats))
        except (KeyboardInterrupt, asyncio.CancelledError):
            interrupted = True
        saved = load_subject(subject_dir)
    except (OSError, ValueError, KeyringError) as error:
        raise typer.BadParameter(str(error)) from error

    _print_findings(console, saved, subject_dir)
    filters = LinkFilters(free_only=free, no_signup=no_signup, include_dead=show_all)
    _print_subject_links(console, Target(fact.kind, fact.value, fact.value), filters, 0 if interrupted else open_count)
    console.print(Text(f"Subject folder: {subject_dir}"), soft_wrap=True)
    credits = credits_for(saved)
    tool_count = sum(credit.kind == "tool" for credit in credits)
    site_count = sum(credit.kind == "site" for credit in credits)
    console.print(f"Credits: {tool_count} tools, {site_count} sites — see report or sn00p credits")
    if interrupted:
        raise typer.Exit(130)
    if proxy.url is None and (notice := updates.cached_notice()):
        Console(stderr=True).print(Text(notice, style="dim"))


def _print_links(links: list[LauncherLink], show_all: bool, console: Console | None = None) -> None:
    console = console or Console()
    if not links:
        console.print("No links match this target and filters.")
        return
    categories: dict[str, list[LauncherLink]] = {}
    for link in links:
        category = link.category_path[0] if link.category_path else "General"
        categories.setdefault(category, []).append(link)

    hints = sorted({link.paste_hint.partition(": ")[2] for link in links if link.paste_hint})
    if hints:
        console.print(Text("Links marked * open the site's homepage; search there for: " + ", ".join(hints), style="dim"))

    narrow = console.width < 60
    for category, rows in categories.items():
        table = Table(title=Text(category, style="bold"), title_justify="left", box=None, pad_edge=False)
        if narrow:
            table.show_header = False
            table.add_column(overflow="fold")
        else:
            table.add_column("name", no_wrap=True, max_width=28)
            table.add_column("tags", no_wrap=True, style="dim")
            table.add_column("link", overflow="fold")
        for link in rows if show_all else rows[:15]:
            signup = {True: "signup", False: None, None: None}[link.registration]
            tags = " ".join(tag for tag in (link.pricing, signup, link.opsec if link.opsec == "active" else None) if tag)
            destination = Text(link.url, style=f"link {link.url}")
            if link.paste_hint:
                destination.append(" *", style="dim")
            if narrow:
                label = Text(link.name)
                if tags:
                    label.append(f" · {tags}", style="dim")
                table.add_row(Text.assemble(label, "\n", destination))
            else:
                table.add_row(Text(link.name), Text(tags), destination)
        console.print(table)
        if not show_all and len(rows) > 15:
            console.print(f"+{len(rows) - 15} more (use --all)")


@app.command("links")
def links_command(
    target: str,
    forced: Annotated[str | None, typer.Option("--type")] = None,
    region: Annotated[str | None, typer.Option("--region")] = None,
    free: Annotated[bool, typer.Option("--free")] = False,
    no_signup: Annotated[bool, typer.Option("--no-signup")] = False,
    passive: Annotated[bool, typer.Option("--passive")] = False,
    show_all: Annotated[bool, typer.Option("--all")] = False,
    open_count: Annotated[int, typer.Option("--open", min=0)] = 0,
    json_output: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """List resources and prefilled links for a target."""
    try:
        detected = detect(target, forced, region)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--type") from error

    catalogue = load_framework()
    if catalogue.notice:
        typer.echo(catalogue.notice, err=True)
    if detected.hint:
        typer.echo(f"Guessed {detected.kind}. {detected.hint}.", err=True)

    filters = LinkFilters(free_only=free, no_signup=no_signup, passive_only=passive, include_dead=show_all)
    links = links_for(detected, catalogue.entries, load_overlay(), filters)
    if json_output:
        typer.echo(json.dumps([asdict(link) for link in links]))
    else:
        _print_links(links, show_all)

    for link in islice((link for link in links if link.filled), open_count):
        webbrowser.open(link.url, new=2)


@app.command("credits")
def credits_command(name: Annotated[str | None, typer.Argument()] = None) -> None:
    """Show source and license credits."""
    credits = available_credits()
    if name is not None:
        credits = [credit for credit in credits if credit.name.casefold() == name.casefold()]
    console = Console()
    if not credits:
        console.print("No matching credits.")
        return
    table = Table(box=None)
    table.add_column("name", ratio=2)
    table.add_column("author", ratio=1)
    table.add_column("license", ratio=1)
    table.add_column("source", ratio=3, overflow="fold")
    for credit in credits:
        table.add_row(Text(credit.name), Text(credit.author), Text(credit.license), Text(credit.url))
    console.print(table)


@config_app.command("set")
def config_set(key: str, value: str) -> None:
    """Store a setting or API credential."""
    try:
        if key.endswith("_key"):
            set_api_key(key, value)
        else:
            update_setting(key, value)
    except (ValueError, KeyringError, OSError) as error:
        raise typer.BadParameter(str(error)) from error


@config_app.command("get")
def config_get(key: Annotated[str | None, typer.Argument()] = None) -> None:
    """Show settings and masked API credentials."""
    try:
        config = Config.load()
        settings = {}
        if config.proxy:
            parts = urlsplit(config.proxy)
            if "@" in parts.netloc:
                parts = parts._replace(netloc="****@" + parts.netloc.rsplit("@", 1)[1])
            settings["proxy"] = parts.geturl()
        if config.cases_dir is not None:
            settings["cases_dir"] = json.dumps(str(config.cases_dir), ensure_ascii=False)
        settings["concurrency"] = str(config.concurrency)
        settings["update_check"] = "on" if config.update_check else "off"
        settings["theme"] = config.theme if config.theme is not None else "default"
        for name, value in settings.items():
            if key is None or key == name:
                typer.echo(f"{name} = {value}")
        if key is not None and not key.endswith("_key"):
            return
        for name in api_key_names():
            if key is not None and key != name:
                continue
            secret = get_api_key(name)
            if secret is not None:
                suffix = secret[-4:] if len(secret) > 4 else ""
                typer.echo(f"{name} = ****{suffix}")
    except (ValueError, KeyringError, OSError) as error:
        raise typer.BadParameter(str(error)) from error


@config_app.command("unset")
def config_unset(key: str) -> None:
    """Remove a setting or API credential."""
    try:
        if key.endswith("_key"):
            delete_api_key(key)
        else:
            update_setting(key, None)
    except (ValueError, KeyringError, OSError) as error:
        raise typer.BadParameter(str(error)) from error
