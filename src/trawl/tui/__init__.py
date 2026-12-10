"""Terminal UI for trawl. `run_tui` is what `trawl` / `trawl tui` call."""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

WEB_HOST = "127.0.0.1"  # never expose the UI beyond this machine


def web_command(subject_dir: Path | None) -> str:
    """Command textual-serve runs for each browser session."""
    parts = [sys.executable, "-m", "trawl", "tui"]
    if subject_dir is not None:
        parts += ["--subject", str(subject_dir)]
    return subprocess.list2cmdline(parts) if sys.platform == "win32" else shlex.join(parts)


def run_tui(subject_dir: Path | None = None, web: bool = False, port: int = 8566) -> None:
    if web:
        from textual_serve.server import Server

        print(f"trawl is running at http://{WEB_HOST}:{port} (only this computer can open it). Ctrl+C stops it.")
        Server(web_command(subject_dir), host=WEB_HOST, port=port, title="trawl").serve()
        return

    from trawl.tui.app import TrawlApp

    TrawlApp(subject_dir=subject_dir).run()
