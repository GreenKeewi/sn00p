"""Apply a release update and compare installed tools with the current pins."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import typer
from uv import find_uv_bin

from sn00p import __version__, updates
from sn00p.config import Config, tomllib
from sn00p.paths import data_dir
from sn00p.tools.commands import _install_tools
from sn00p.tools.installer import installed_version
from sn00p.tools.manifest import load_manifests

_WINDOWS = os.name == "nt"


def _review_tools(*, yes: bool, check: bool) -> None:
    changed = []
    for manifest in load_manifests().values():
        version = installed_version(manifest)
        if version is not None and version != manifest.version:
            changed.append(manifest)
            typer.echo(f"{manifest.name}: installed {version}, expected {manifest.version}")
    if not changed:
        typer.echo("Installed tools match this version's pins.")
    elif not check:
        if yes or (typer.get_text_stream("stdin").isatty() and typer.confirm("Reinstall these tools?", default=False)):
            _install_tools(changed)
        elif not typer.get_text_stream("stdin").isatty():
            typer.echo("Run sn00p update --yes to reinstall them.")


def _apply_release(source: str, receipt_path: Path, *, yes: bool) -> None:
    prefix = receipt_path.parent
    receipt = tomllib.loads(receipt_path.read_text(encoding="utf-8"))
    entrypoint = next(
        Path(entry["install-path"]) for entry in receipt["tool"]["entrypoints"]
        if entry["name"] == "sn00p"
    )
    # Update the environment that launched us, including installations in custom uv directories.
    env = {**os.environ, "UV_TOOL_DIR": str(prefix.parent), "UV_TOOL_BIN_DIR": str(entrypoint.parent)}
    install = [find_uv_bin(), "tool", "install", "--force", source]
    review = [sys.executable, "-I", "-m", "sn00p.update_cli", *(["--yes"] if yes else [])]
    if _WINDOWS:
        script = Path(__file__).with_name("_windows_update.py")
        # The Python process and its venv redirector both have files open in the tool env.
        parent = os.getppid() if sys._base_executable != sys.executable else 0
        interactive = typer.get_text_stream("stdin").isatty()
        flags = subprocess.CREATE_NEW_CONSOLE if interactive else subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(
            [sys._base_executable, "-I", str(script), str(os.getpid()), str(parent), json.dumps(install),
             json.dumps(review), str(data_dir())],
            env=env, creationflags=flags,
        )
        typer.echo("Update started. See the update window for the result." if interactive
                   else "Update started. It will continue after sn00p exits.")
        return
    subprocess.run(install, env=env, check=True)
    subprocess.run(review, env=env, check=True)


def update(
    check: Annotated[bool, typer.Option("--check", help="Report versions without making changes.")] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Reinstall tools with changed pins without asking.")] = False,
) -> None:
    """Check for or install the latest sn00p release."""
    try:
        config = Config.load()
        tag = updates.latest_release(config.proxy)
        if tag is None:
            if config.proxy:
                typer.echo("Could not check for a release through the configured proxy. Check the proxy and try again.", err=True)
            else:
                typer.echo("Could not find a published release. Check your connection and try again.", err=True)
            if check:
                _review_tools(yes=False, check=True)
            raise typer.Exit(1)
        source = f"git+{updates.REPO}@{tag}"
        receipt_path = Path(sys.prefix) / "uv-receipt.toml"
        if not check and not receipt_path.is_file():
            typer.echo(f"uv tool install --force {source}")
            raise typer.Exit(1)
        if check or not updates.is_newer(tag):
            typer.echo(f"sn00p {__version__} installed. Latest release is {tag[1:]}.")
            _review_tools(yes=yes, check=check)
        elif config.proxy:
            typer.echo(f"sn00p {tag[1:]} is available. Release installation is skipped while a proxy is set.", err=True)
            raise typer.Exit(1)
        else:
            _apply_release(source, receipt_path, yes=yes)
    except subprocess.CalledProcessError as error:
        typer.echo(f"Update failed (exit {error.returncode}). See the output above.", err=True)
        raise typer.Exit(1) from None
    except (OSError, ValueError, KeyError, StopIteration, TypeError):
        typer.echo("Could not start the update. Run the installer again to repair the installation.", err=True)
        raise typer.Exit(1) from None


if __name__ == "__main__":
    # Run in the upgraded interpreter so manifest and installer changes take effect together.
    typer.echo(f"sn00p {__version__} installed.")
    try:
        _review_tools(yes="--yes" in sys.argv[1:], check=False)
    except typer.Exit as error:
        sys.exit(error.exit_code)
