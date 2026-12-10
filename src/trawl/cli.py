import json
import webbrowser
from dataclasses import asdict
from itertools import islice
from typing import Annotated
from urllib.parse import urlsplit

import typer
from keyring.errors import KeyringError
from rich.console import Console
from rich.table import Table
from rich.text import Text

from trawl import __version__
from trawl.catalogue.framework import load_framework
from trawl.catalogue.launcher import LinkFilters, links_for
from trawl.catalogue.overlay import load_overlay
from trawl.config import Config, api_key_names, delete_api_key, get_api_key, set_api_key, update_setting
from trawl.detect import detect
from trawl.models import LauncherLink
from trawl.report.render import available_credits
from trawl.tools.commands import app as tools_app

app = typer.Typer()
config_app = typer.Typer(help="Manage local settings and API credentials.")
app.add_typer(config_app, name="config")
app.add_typer(tools_app, name="tools")


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"trawl {__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main(
    version: Annotated[bool, typer.Option("--version", callback=_show_version, is_eager=True)] = False,
) -> None:
    """Launch OSINT resources for a target."""


def _print_links(links: list[LauncherLink], show_all: bool) -> None:
    console = Console()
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

    for category, rows in categories.items():
        table = Table(title=Text(category, style="bold"), title_justify="left", box=None, pad_edge=False)
        table.add_column("name", no_wrap=True, max_width=28)
        table.add_column("tags", no_wrap=True, style="dim")
        table.add_column("link", overflow="fold")
        for link in rows if show_all else rows[:15]:
            signup = {True: "signup", False: None, None: None}[link.registration]
            tags = " ".join(tag for tag in (link.pricing, signup, link.opsec if link.opsec == "active" else None) if tag)
            destination = Text(link.url, style=f"link {link.url}")
            if link.paste_hint:
                destination.append(" *", style="dim")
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
def config_get() -> None:
    """Show settings and masked API credentials."""
    try:
        config = Config.load()
        if config.proxy:
            parts = urlsplit(config.proxy)
            if "@" in parts.netloc:
                parts = parts._replace(netloc="****@" + parts.netloc.rsplit("@", 1)[1])
            typer.echo(f"proxy = {parts.geturl()}")
        if config.cases_dir is not None:
            typer.echo("cases_dir = " + json.dumps(str(config.cases_dir), ensure_ascii=False))
        typer.echo(f"concurrency = {config.concurrency}")
        for name in api_key_names():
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
