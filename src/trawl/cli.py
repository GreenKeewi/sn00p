from typing import Annotated

import typer

from trawl import __version__

app = typer.Typer()


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"trawl {__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main(
    version: Annotated[bool, typer.Option("--version", callback=_show_version, is_eager=True)] = False,
) -> None:
    """Launch OSINT resources for a target."""
