"""Terminal UI for trawl. `run_tui` is what `trawl` / `trawl tui` call."""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

from trawl.tui.web import WEB_HOST  # never expose the UI beyond this machine


def web_command(subject_dir: Path | None) -> str:
    """Command textual-serve runs for each browser session."""
    parts = [sys.executable, "-m", "trawl", "tui"]
    if subject_dir is not None:
        parts += ["--subject", str(subject_dir)]
    return subprocess.list2cmdline(parts) if sys.platform == "win32" else shlex.join(parts)


def run_tui(subject_dir: Path | None = None, web: bool = False, port: int = 8566) -> None:
    if web:
        from trawl.tui.web import LocalServer

        server = LocalServer(web_command(subject_dir), port=port)
        print("trawl is running in your browser. Open this link (it only works on this computer):")
        print(f"  {server.launch_url}")
        print("Ctrl+C stops it.")
        server.serve()
        return

    from trawl.tui.app import TrawlApp

    TrawlApp(subject_dir=subject_dir).run()
