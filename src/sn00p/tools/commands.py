from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from sn00p.catalogue.framework import load_framework
from sn00p.config import Config
from sn00p.proxy import ProxySettings
from sn00p.tools.installer import doctor, install, installed_version, is_supported, remove
from sn00p.tools.manifest import ManifestError, ToolManifest, load_manifests

app = typer.Typer(help="Manage isolated tool installations.")


@app.callback()
def tools_options(
    ctx: typer.Context,
    manifests_dir: Annotated[Path | None, typer.Option(hidden=True, exists=True, file_okay=False)] = None,
) -> None:
    ctx.obj = manifests_dir


def _manifests(ctx: typer.Context) -> dict[str, ToolManifest]:
    try:
        return load_manifests(ctx.obj)
    except (OSError, ManifestError) as error:
        raise typer.BadParameter(str(error)) from error


def _named(manifests: dict[str, ToolManifest], name: str) -> ToolManifest:
    try:
        return manifests[name]
    except KeyError:
        raise typer.BadParameter(f"unknown tool {name!r}", param_hint="name") from None


def _install_tools(manifests: list[ToolManifest], *, latest: bool = False) -> None:
    proxy = ProxySettings(Config.load().proxy)
    failed = False
    for manifest in manifests:
        result = install(manifest, latest=latest, proxy=proxy, progress=typer.echo)
        typer.echo(f"{manifest.name}: {result.message}", err=not result.ok)
        failed |= not result.ok
    if failed:
        raise typer.Exit(1)


@app.command("list")
def tools_list(ctx: typer.Context) -> None:
    """Show available tools and their install state."""
    manifests = _manifests(ctx)
    if not manifests:
        typer.echo("No tool manifests available.")
        return
    table = Table(box=None, pad_edge=False, collapse_padding=True)
    for title in ("name", "kinds", "opsec", "installed", "pinned", "supported", "maintained", "proxy"):
        table.add_column(title, overflow="fold", no_wrap=title in {"installed", "pinned", "supported", "maintained", "proxy"})
    for manifest in manifests.values():
        kinds = ", ".join(sorted({kind for mode in manifest.modes for kind in mode.target_kinds}))
        opsec = ", ".join(sorted({mode.opsec for mode in manifest.modes}, reverse=True))
        table.add_row(
            Text(manifest.name), Text(kinds), Text(opsec), Text(installed_version(manifest) or "—"),
            Text(manifest.version), Text("yes" if is_supported(manifest) else "no"),
            Text("yes" if manifest.maintained else "no"),
            Text(manifest.proxy),
        )
    console = Console()
    console.print(table)
    console.print()
    for manifest in manifests.values():
        console.print(Text(f"{manifest.name} ({manifest.author}, {manifest.license}) {manifest.repo}"))


@app.command("install")
def tools_install(ctx: typer.Context, name: str, latest: bool = False) -> None:
    """Install one tool, or use 'all' for all supported tools."""
    manifests = _manifests(ctx)
    if name == "all":
        selected = []
        for manifest in manifests.values():
            if is_supported(manifest):
                selected.append(manifest)
            else:
                typer.echo(f"{manifest.name}: unavailable on this platform")
    else:
        selected = [_named(manifests, name)]
    if not selected:
        typer.echo("No supported tools to install.")
        return
    if latest:
        typer.echo("Installing outside the manifest pin may break parsing.", err=True)
    _install_tools(selected, latest=latest)


@app.command("update")
def tools_update(ctx: typer.Context) -> None:
    """Refresh the catalogue and restore installed tools to their manifest pins."""
    manifests = _manifests(ctx)
    catalogue = load_framework(refresh=True)
    typer.echo(catalogue.notice or "Catalogue refreshed.")
    updates = [
        manifest for manifest in manifests.values()
        if is_supported(manifest) and (version := installed_version(manifest)) and version != manifest.version
    ]
    if updates:
        _install_tools(updates)
    else:
        typer.echo("No installed tools need an update.")


@app.command("remove")
def tools_remove(ctx: typer.Context, name: str) -> None:
    """Remove the tool's isolated installation."""
    manifest = _named(_manifests(ctx), name)
    try:
        remove(manifest)
    except (OSError, ValueError) as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(f"{manifest.name}: removed")


@app.command("doctor")
def tools_doctor(ctx: typer.Context, fix: bool = False) -> None:
    """Check tool installations and optionally repair missing or broken tools."""
    manifests = _manifests(ctx)
    items = doctor(manifests)
    if not items:
        typer.echo("No tool manifests available.")
    for item in items:
        typer.echo(f"{item.tool}: {item.state} ({item.message})")
    if fix:
        _install_tools([manifests[item.tool] for item in items if item.state in {"missing", "broken"}])
