"""Render the demo sn00p workspace used on the website and in the README.

Usage: python scripts/tui_screenshot.py OUT_DIR   (writes OUT_DIR/tui.svg)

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

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
out = Path(sys.argv[1])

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
    async with app.run_test(size=(110, 30)) as pilot:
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
        app.save_screenshot("tui.svg", str(out))

asyncio.run(main())
