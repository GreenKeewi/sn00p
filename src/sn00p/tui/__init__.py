"""Terminal UI for sn00p. `run_tui` is what `sn00p` / `sn00p tui` call."""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

from sn00p.tui.web import WEB_HOST  # never expose the UI beyond this machine


def web_command(subject_dir: Path | None) -> str:
    """Command textual-serve runs for each browser session."""
    parts = [sys.executable, "-m", "sn00p", "tui"]
    if subject_dir is not None:
        parts += ["--subject", str(subject_dir)]
    return subprocess.list2cmdline(parts) if sys.platform == "win32" else shlex.join(parts)


def run_tui(subject_dir: Path | None = None, web: bool = False, port: int = 8566) -> None:
    if web:
        from sn00p.tui.web import LocalServer

        server = LocalServer(web_command(subject_dir), port=port)
        print("sn00p is running in your browser. Open this link (it only works on this computer):")
        print(f"  {server.launch_url}")
        print("Ctrl+C stops it.")
        server.serve()
        return

    from sn00p.tui.app import Sn00pApp

    Sn00pApp(subject_dir=subject_dir).run()
