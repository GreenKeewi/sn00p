"""Render the demo sn00p workspace used on the website and in the README.

Usage: python scripts/tui_screenshot.py OUT_DIR [default|site-a|site-b]

Writes OUT_DIR/tui.svg (default dark theme, with window frame, for the README) or
OUT_DIR/tui-site-a.svg / tui-site-b.svg: flat light renders in the website's palettes,
cropped to the terminal and set in Courier New to match the site's code boxes.

The subject is fictional: every email address uses a reserved .example domain and the
username is a made-up demo handle. No tool runs; results come from the test FakeBackend.
"""
import asyncio, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.tui.test_app import FakeBackend, account
from sn00p.models import Fact, Finding, finding_id
from sn00p.tui.app import Sn00pApp
from sn00p.tui.backend import ToolEvent
from textual.theme import Theme
import re

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
out = Path(sys.argv[1])
variant = sys.argv[2] if len(sys.argv) > 2 else "default"

# Website palettes (see the Paper designs): A = green-bar printer paper, B = hypertext blue.
THEMES = {
    "site-a": Theme(name="site-a", primary="#2E6B3F", accent="#2E6B3F", foreground="#000000",
                    background="#FFFFFF", surface="#FFFFFF", panel="#E9E9E1", dark=False,
                    variables={"footer-key-foreground": "#2E6B3F", "block-cursor-text-style": "bold"}),
    "site-b": Theme(name="site-b", primary="#0645AD", accent="#0645AD", foreground="#000000",
                    background="#FFFFFF", surface="#FFFFFF", panel="#EEEEEE", dark=False,
                    variables={"footer-key-foreground": "#0645AD", "block-cursor-text-style": "bold"}),
}
COLUMNS, ROWS = 110, 30

async def main():
    backend = FakeBackend(out)
    folder = backend.create_subject("Jordan Lee")
    s = backend.subjects[folder]
    s.facts = [
        Fact("f1", "name", "Jordan Lee", "user", None, NOW),
        Fact("f2", "email", "jordan@lee.example", "user", None, NOW),
        Fact("f3", "username", "jlee_demo", "user", None, NOW),
        Fact("f4", "location", "Toronto", "user", None, NOW),
    ]
    gh = account("https://github.com/jlee_demo", ["f3"], name=["Jordan Lee"], location=["Toronto, Canada"],
                 emails=["jordan@lee.example", "j.lee@work.example"], site=["GitHub"])
    s.findings = [
        gh,
        account("https://gitlab.com/jlee_demo", ["f3"], name=["Jordan Lee"], site=["GitLab"]),
        account("https://keybase.io/jlee_demo", ["f3"], location=["Toronto"], site=["Keybase"]),
        account("https://news.ycombinator.com/user?id=jlee_demo", ["f3"], site=["HackerNews"]),
        account("https://www.reddit.com/user/jlee_demo", ["f3"], site=["Reddit"]),
        account("https://www.chess.com/member/jlee_demo", ["f3"], site=["Chess.com"]),
        account("https://forum.example/u/jlee_demo", ["f3"], name=["Jamie Long"], location=["Perth"]),
    ]
    stranger = s.findings[-1]
    s.verdicts = {gh.id: "confirmed", stranger.id: "rejected"}
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(COLUMNS, ROWS)) as pilot:
        if variant in THEMES:
            app.register_theme(THEMES[variant])
            app.theme = variant
        await pilot.pause()
        for event in (
            ToolEvent("sherlock", "f3", "ok", ""),
            ToolEvent("maigret", "f3", "ok", ""),
            ToolEvent("holehe", "f2", "ok", ""),
        ):
            app.screen.on_tool_event(event)
        await pilot.pause()
        app.screen.query_one("#findings").focus()
        await pilot.press("down")
        await pilot.pause()
        svg = app.export_screenshot()
    name = "tui.svg" if variant == "default" else f"tui-{variant}.svg"
    if variant in THEMES:
        svg = _flatten(svg, THEMES[variant].background)
    (out / name).write_text(svg, encoding="utf-8")


def _flatten(svg: str, background: str) -> str:
    """Crop Rich's window frame away and use the site's monospace font."""
    cell_w, cell_h = 0.61 * 20, 1.22 * 20  # Rich's export metrics at font size 20
    width, height = COLUMNS * cell_w, ROWS * cell_h
    svg = re.sub(r'viewBox="[^"]*"', f'viewBox="9 41 {width:g} {height:g}"', svg, count=1)
    svg = re.sub(r'<rect fill="#[0-9a-fA-F]+" stroke=[^>]*rx="8"/>', f'<rect fill="{background}" x="0" y="0" width="1400" height="900"/>', svg, count=1)
    return svg.replace('"Fira Code"', '"Courier New"').replace("Fira Code, monospace", '"Courier New", monospace')

asyncio.run(main())
