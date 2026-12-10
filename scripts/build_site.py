"""Build the sn00p website (plain static HTML) into OUT_DIR.

Usage: python scripts/build_site.py OUT_DIR

Tool rows and credits come from the tool manifests and catalogue overlay, and the
changelog from CHANGELOG.md, so the site can't drift from the code.
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape

from sn00p import __version__
from sn00p.report.render import available_credits
from sn00p.tools.manifest import load_manifests

ROOT = Path(__file__).resolve().parents[1]
SLUG = "GreenKeewi/sn00p"
REPO = f"https://github.com/{SLUG}"
INTRO_TOOLS = {"sherlock", "maigret", "holehe", "theHarvester", "subfinder"}
BUILT_WITH = [
    ("uv", "https://github.com/astral-sh/uv"), ("Textual", "https://github.com/Textualize/textual"),
    ("Rich", "https://github.com/Textualize/rich"), ("Typer", "https://github.com/fastapi/typer"),
    ("httpx", "https://github.com/encode/httpx"),
    ("phonenumbers", "https://github.com/daviddrysdale/python-phonenumbers"),
    ("tldextract", "https://github.com/john-kurkowski/tldextract"), ("keyring", "https://github.com/jaraco/keyring"),
    ("platformdirs", "https://github.com/tox-dev/platformdirs"), ("Jinja", "https://github.com/pallets/jinja"),
]


def _tool_rows() -> list[dict]:
    rows = []
    order = {"username": 0, "email": 1, "phone": 2, "domain": 3, "file": 4}

    def key(manifest):
        kinds = [kind for mode in manifest.modes for kind in mode.target_kinds]
        return (min(order.get(kind, 9) for kind in kinds), manifest.name.casefold())

    for manifest in sorted(load_manifests().values(), key=key):
        takes = sorted({kind for mode in manifest.modes for kind in mode.target_kinds})
        parts = urlsplit(manifest.repo)
        owner = parts.path.strip("/").split("/")[0]
        if takes == ["file"]:
            proxy = "runs offline"
        elif manifest.proxy == "none":
            proxy = "skipped while a proxy is set"
        else:
            proxy = "works through a proxy"
        rows.append({
            "name": manifest.name, "author": manifest.author, "license": manifest.license,
            "repo": manifest.repo, "repo_label": f"{parts.hostname}/{owner}",
            "description": manifest.description[0].lower() + manifest.description[1:].rstrip("."),
            "version": f"v{manifest.version}" if "." in manifest.version else manifest.version,
            "takes": ", ".join(takes), "maintained": manifest.maintained, "proxy": proxy,
        })
    return rows


def _releases() -> list[dict]:
    releases: list[dict] = []
    for line in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").splitlines():
        heading = re.match(r"^## (\S+) - (\d{4}-\d{2}-\d{2})$", line)
        if heading:
            releases.append({"version": heading[1], "date": heading[2], "items": []})
        elif line.startswith("- ") and releases:
            releases[-1]["items"].append(line[2:])
    return releases


def build(out: Path) -> list[Path]:
    env = Environment(loader=FileSystemLoader(ROOT / "site"), autoescape=select_autoescape(("j2",)))
    tools = _tool_rows()
    sites = sorted((c for c in available_credits() if c.kind == "site"), key=lambda c: c.name.casefold())
    context = {
        "version": __version__, "repo": REPO, "slug": SLUG, "tools": tools,
        "tool_names": ", ".join(t["name"] for t in tools if t["name"] in INTRO_TOOLS) + "…",
        "sites": sites, "built_with": BUILT_WITH, "releases": _releases(),
    }
    pages = {"index.html": "sn00p: OSINT workbench", "credits.html": "credits · sn00p",
             "changelog.html": "changelog · sn00p"}
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, title in pages.items():
        html = env.get_template(name + ".j2").render(title=title, **context)
        (out / name).write_text(html, encoding="utf-8")
        written.append(out / name)
    shutil.copyfile(ROOT / "site" / "style.css", out / "style.css")
    (out / "images").mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "docs" / "images" / "tui.png", out / "images" / "tui.png")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    # Short install URLs: sn00p.harshs.dev/install.sh and /install.ps1, served as plain text.
    for name in ("install.sh", "install.ps1"):
        shutil.copyfile(ROOT / "install" / name, out / name)
    (out / "_headers").write_text(
        "/install.sh\n  Content-Type: text/plain; charset=utf-8\n  Cache-Control: no-cache\n"
        "/install.ps1\n  Content-Type: text/plain; charset=utf-8\n  Cache-Control: no-cache\n",
        encoding="utf-8",
    )
    return written


if __name__ == "__main__":
    for path in build(Path(sys.argv[1])):
        print(path)
