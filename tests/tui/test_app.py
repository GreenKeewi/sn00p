from __future__ import annotations

import asyncio
import sys
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.text import Text
from textual.color import Color
from textual.constants import DEFAULT_THEME
from textual.widgets import DataTable, Input, Select, Static, TabbedContent, Tabs

from sn00p import store
from sn00p.config import Config
from sn00p.findings import finding_id
from sn00p.models import Credit, Fact, Finding, LauncherLink, Subject, ToolStatus
from sn00p.profile import PROFILE_EMPTY
from sn00p.tui import WEB_HOST, web, web_command
from sn00p.tui import app as workspace
from sn00p.tui.app import ConfirmScreen, SubjectListScreen, SubjectScreen, Sn00pApp, check_fact
from sn00p.tui.backend import EngineBackend, ToolEvent

NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def account(url: str, seeds: list[str], **attributes: list[str]) -> Finding:
    return Finding(
        kind="account", value=url, url=url, confidence=0.5, sources=["maigret"], raw_ref=None,
        id=finding_id("account", url), attributes=attributes, seed_facts=seeds,
    )


class FakeBackend:
    """In-memory stand-in for EngineBackend; records what the UI asked for."""

    def __init__(self, tmp: Path, missing: list[str] | None = None) -> None:
        self.tmp = tmp
        self.subjects: dict[Path, Subject] = {}
        self.missing = missing or []
        self.ran: list[str] = []
        self.installed: list[str] = []
        self.verdicts: list[tuple[str, str]] = []
        self.run_findings: list[Finding] = []

    def cases_dir(self) -> Path:
        return self.tmp

    def list_subjects(self):
        return [(d, s.label, len(s.facts), len(s.findings)) for d, s in self.subjects.items()]

    def create_subject(self, label: str) -> Path:
        folder = self.tmp / label.lower().replace(" ", "-")
        self.subjects[folder] = Subject("s1", label, NOW, [], [], {}, [])
        return folder

    def load(self, folder: Path) -> Subject:
        return self.subjects[folder]

    def add_fact(self, folder: Path, kind: str, value: str) -> Fact:
        fact = Fact(f"f{len(self.subjects[folder].facts) + 1}", kind, value, "user", None, NOW)
        self.subjects[folder].facts.append(fact)
        return fact

    def remove_fact(self, folder: Path, fact_id: str) -> None:
        subject = self.subjects[folder]
        subject.facts = [f for f in subject.facts if f.id != fact_id]

    def add_lead(self, folder: Path, kind: str, value: str, from_finding: str) -> Fact:
        fact = Fact(f"f{len(self.subjects[folder].facts) + 1}", kind, value, "lead", from_finding, NOW)
        self.subjects[folder].facts.append(fact)
        return fact

    def set_verdict(self, folder: Path, finding_id: str, verdict: str) -> None:
        self.verdicts.append((finding_id, verdict))
        self.subjects[folder].verdicts[finding_id] = verdict

    def set_active(self, folder: Path, active: bool) -> None:
        self.subjects[folder].active = active

    notice: str | None = None

    def update_notice(self) -> str | None:
        return self.notice

    def proxy_label(self) -> str:
        return "none"

    def missing_tools(self, kind: str, active: bool) -> list[str]:
        return [] if self.installed else list(self.missing)

    def install_tools(self, names, progress):
        self.installed.extend(names)
        return [f"{n}: installed" for n in names]

    async def run_fact(self, folder: Path, fact_id: str, on_event) -> None:
        self.ran.append(fact_id)
        on_event(ToolEvent("maigret", fact_id, "running", ""))
        await asyncio.sleep(0)
        self.subjects[folder].findings.extend(replace(f, seed_facts=[fact_id]) for f in self.run_findings)
        on_event(ToolEvent("maigret", fact_id, "ok", ""))

    def links(self, subject, per_fact):
        return [(fact, LauncherLink(
            "GitHub profile", f"https://github.com/{fact.value}", True, None, ("Username",), "free", False,
            "passive", "live", "overlay", None,
        )) for fact in subject.facts]

    def credits(self, subject):
        return [Credit("Maigret", "soxoj", "MIT", "https://github.com/soxoj/maigret", "tool")]


@pytest.fixture
def jordan(tmp_path: Path) -> tuple[FakeBackend, Path]:
    backend = FakeBackend(tmp_path)
    folder = backend.create_subject("Jordan Lee")
    subject = backend.subjects[folder]
    subject.facts = [
        Fact("f1", "name", "Jordan Lee", "user", None, NOW),
        Fact("f2", "email", "j@lee.dev", "user", None, NOW),
        Fact("f3", "username", "jlee_dev", "user", None, NOW),
        Fact("f4", "location", "Toronto", "user", None, NOW),
    ]
    strong = account("https://github.com/jlee_dev", ["f3"], name=["Jordan Lee"], location=["Toronto, Canada"],
                     emails=["j@lee.dev", "jordan.lee@gmail.com"])
    weak = account("https://reddit.com/user/jlee_dev", ["f3"])
    stranger = account("https://example.org/u/jlee_dev", ["f3"], name=["Jamie Long"])
    subject.findings = [weak, strong, stranger]
    subject.verdicts = {stranger.id: "rejected"}
    return backend, folder


async def open_subject(backend: FakeBackend, folder: Path) -> tuple[Sn00pApp, object]:
    app = Sn00pApp(backend=backend, subject_dir=folder)
    return app, app.run_test(size=(120, 40))


def rows(app: Sn00pApp, table_id: str) -> list[list[str]]:
    table = app.screen.query_one(f"#{table_id}", DataTable)
    return [[str(cell) for cell in table.get_row_at(i)] for i in range(table.row_count)]


@pytest.mark.asyncio
async def test_findings_sorted_by_match_and_rejected_hidden(jordan):
    backend, folder = jordan
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        table = rows(app, "findings")
        assert [r[1] for r in table] == ["github.com/jlee_dev", "reddit.com/user/jlee_dev"]
        assert table[0][0] == "●●● strong" and "name matches" in table[0][2]
        assert table[1][0] == "●○○ unverified" and table[1][2] == "only shares the username"


@pytest.mark.asyncio
async def test_filter_cycles_to_rejected(jordan):
    backend, folder = jordan
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.screen.query_one("#findings").focus()
        for _ in range(3):  # all → strong → confirmed → rejected
            await pilot.press("f")
        assert [r[1] for r in rows(app, "findings")] == ["example.org/u/jlee_dev"]


@pytest.mark.asyncio
async def test_verdict_keys_persist_through_backend(jordan):
    backend, folder = jordan
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.screen.query_one("#findings").focus()
        await pilot.press("down", "n")  # reddit → not them
        await pilot.pause()
        reddit = finding_id("account", "https://reddit.com/user/jlee_dev")
        assert backend.verdicts == [(reddit, "rejected")]
        assert [r[1] for r in rows(app, "findings")] == ["github.com/jlee_dev"]
        await pilot.press("y")
        github = finding_id("account", "https://github.com/jlee_dev")
        assert backend.verdicts[-1] == (github, "confirmed")


@pytest.mark.asyncio
async def test_verdict_keys_do_nothing_outside_findings(jordan):
    backend, folder = jordan
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.screen.query_one("#facts").focus()
        await pilot.press("y")
        assert backend.verdicts == []


@pytest.mark.asyncio
async def test_lead_needs_enter_then_runs(jordan):
    backend, folder = jordan
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        assert backend.ran == []  # leads never run on their own
        assert rows(app, "leads")[0][0] == "email jordan.lee@gmail.com"
        app.screen.query_one("#tabs").active = "tab-leads"
        app.screen.query_one("#leads").focus()
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        new = backend.subjects[folder].facts[-1]
        assert (new.kind, new.value, new.source) == ("email", "jordan.lee@gmail.com", "lead")
        assert backend.ran == [new.id]


@pytest.mark.asyncio
async def test_add_fact_runs_tools_and_shows_status(tmp_path):
    backend = FakeBackend(tmp_path)
    folder = backend.create_subject("Acme")
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("a")
        await pilot.pause()
        for char in "octocat":
            await pilot.press(char)
        assert "Looks like: username" in str(app.screen.query_one("#check", Static).render())
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert backend.ran == ["f1"]
        assert rows(app, "tools")[0][:3] == ["maigret", "octocat", "✓ done"]


@pytest.mark.asyncio
async def test_missing_tools_prompt_install(tmp_path):
    backend = FakeBackend(tmp_path, missing=["maigret", "sherlock"])
    folder = backend.create_subject("Acme")
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("a")
        await pilot.pause()
        for char in "octocat":
            await pilot.press(char)
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.click("#confirm")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert backend.installed == ["maigret", "sherlock"]
        assert backend.ran == ["f1"]


def test_check_fact_rejects_bad_email_and_local_phone():
    assert check_fact("email", "not-an-email")[0] is None
    assert check_fact("phone", "4165550100")[0] is None
    assert check_fact("phone", "+14165550100")[0] == "phone"
    assert check_fact("auto", "j@lee.dev") == ("email", "Looks like: email")
    assert check_fact("name", "Jordan Lee")[0] == "name"


@pytest.mark.asyncio
async def test_active_toggle_requires_confirm(jordan):
    backend, folder = jordan
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("t")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert backend.subjects[folder].active is False
        await pilot.press("t")
        await pilot.pause()
        await pilot.click("#confirm")
        await pilot.pause()
        assert backend.subjects[folder].active is True


@pytest.mark.asyncio
async def test_open_finding_uses_browser(jordan, monkeypatch):
    opened = []
    monkeypatch.setattr("sn00p.tui.app.webbrowser.open", lambda url, new=0: opened.append(url))
    backend, folder = jordan
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.screen.query_one("#findings").focus()
        await pilot.press("o")
        assert opened == ["https://github.com/jlee_dev"]


@pytest.mark.asyncio
async def test_new_subject_flow_asks_for_first_fact(tmp_path):
    backend = FakeBackend(tmp_path)
    app = Sn00pApp(backend=backend)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        assert isinstance(app.screen, SubjectListScreen)
        await pilot.press("n")
        await pilot.pause()
        for char in "Jordan":
            await pilot.press(char)
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen_stack[-2], SubjectScreen)
        assert isinstance(app.screen.query_one("#value", Input), Input)


def test_web_binds_localhost_and_relaunches_tui(tmp_path):
    assert WEB_HOST == "127.0.0.1"
    command = web_command(tmp_path)
    assert "-m sn00p tui --subject" in command.replace('"', "")


@pytest.fixture
def deletion_case(monkeypatch, tmp_path):
    monkeypatch.setenv("SN00P_HOME", str(tmp_path / "home"))
    Config(update_check=False).save()
    backend = EngineBackend()
    return backend, backend.create_subject("Test subject")


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(120, 40), (42, 27)])
async def test_delete_highlighted_subject(deletion_case, monkeypatch, tmp_path, size):
    backend, folder = deletion_case
    keep = backend.create_subject("Keep this")
    trash = tmp_path / "trash"
    monkeypatch.setattr(store, "send2trash", lambda source: source.rename(trash))
    app = Sn00pApp(backend=backend)
    notices = []
    monkeypatch.setattr(app, "notify", lambda message, **_: notices.append(message))

    async with app.run_test(size=size) as pilot:
        table = app.screen.query_one("#subjects", DataTable)
        table.move_cursor(row=next(i for i, row in enumerate(rows(app, "subjects")) if row[0] == "Test subject"))
        await pilot.press("d")
        assert isinstance(app.screen, ConfirmScreen)
        assert app.screen.focused.id == "cancel"
        assert app.screen.message == 'Delete "Test subject"? It has 0 facts, 0 findings and 0 runs. It goes to the trash.'
        confirm = app.screen.query_one("#confirm")
        assert confirm.region.right <= size[0]
        assert confirm.region.bottom <= size[1]
        await pilot.press("tab", "enter")
        assert isinstance(app.screen, SubjectListScreen)
        assert [row[0] for row in rows(app, "subjects")] == ["Keep this"]
        assert notices == ["Moved “Test subject” to the trash."]

    assert not folder.exists()
    assert (trash / "subject.json").is_file()
    assert keep.is_dir()


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["escape", "enter"])
async def test_delete_cancel_keeps_subject(deletion_case, monkeypatch, key):
    backend, folder = deletion_case
    monkeypatch.setattr(store, "send2trash", lambda _: pytest.fail("cancelled deletion reached trash"))
    app = Sn00pApp(backend=backend)
    async with app.run_test() as pilot:
        await pilot.press("d", key)
        assert isinstance(app.screen, SubjectListScreen)
        assert len(rows(app, "subjects")) == 1
    assert folder.is_dir()


@pytest.mark.asyncio
@pytest.mark.parametrize("confirm_permanent", [False, True])
async def test_delete_tui_asks_again_when_trash_fails(deletion_case, monkeypatch, confirm_permanent):
    backend, folder = deletion_case

    def no_trash(_):
        raise OSError("Trash unavailable")

    monkeypatch.setattr(store, "send2trash", no_trash)
    app = Sn00pApp(backend=backend)
    async with app.run_test() as pilot:
        await pilot.press("d", "tab", "enter")
        assert isinstance(app.screen, ConfirmScreen)
        assert app.screen.message == "No trash here. Delete for good?"
        assert app.screen.focused.id == "cancel"
        assert folder.is_dir()
        if confirm_permanent:
            await pilot.press("tab", "enter")
        else:
            await pilot.press("escape")
        assert isinstance(app.screen, SubjectListScreen)
        assert len(rows(app, "subjects")) == (0 if confirm_permanent else 1)
    assert folder.is_dir() is not confirm_permanent


@pytest.mark.asyncio
async def test_theme_picker_saves_and_restores_theme(jordan, monkeypatch, tmp_path):
    backend, _ = jordan
    monkeypatch.setenv("SN00P_HOME", str(tmp_path / "home"))
    Config(concurrency=2).save()
    app = Sn00pApp(backend=backend)
    theme = "textual-light" if app.theme != "textual-light" else "textual-dark"
    async with app.run_test(size=(120, 40)) as pilot:
        assert Config.load().theme is None
        app.action_change_theme()
        await pilot.press(*theme)
        await pilot.press("enter")
        assert app.theme == theme
        assert Config.load().theme == theme
        assert Config.load().concurrency == 2

    restarted = Sn00pApp(backend=backend)
    assert restarted.theme == theme
    async with restarted.run_test(size=(42, 27)):
        assert restarted.current_theme.name == theme


@pytest.mark.asyncio
async def test_unknown_saved_theme_uses_textual_default(jordan, monkeypatch, tmp_path):
    backend, _ = jordan
    monkeypatch.setenv("SN00P_HOME", str(tmp_path / "home"))
    Config(theme="missing-theme").save()
    app = Sn00pApp(backend=backend)
    async with app.run_test():
        assert app.theme == DEFAULT_THEME
        assert Config.load().theme == "missing-theme"


# ---------------------------------------------------------------- browser mode guard

from sn00p.tui.web import check_request  # noqa: E402

TOKEN, PORT = "s3cret-token", 8566
OK_HOST, OK_ORIGIN = f"127.0.0.1:{PORT}", f"http://127.0.0.1:{PORT}"


def guard(**overrides):
    request = dict(host=OK_HOST, origin=OK_ORIGIN, cookie=TOKEN, query_token=None, path="/ws",
                   token=TOKEN, port=PORT)
    request.update(overrides)
    return check_request(**request)


def test_web_guard_allows_same_origin_with_cookie():
    assert guard().allowed


def test_web_guard_blocks_other_websites():
    assert not guard(origin="https://evil.example").allowed
    assert not guard(origin="http://127.0.0.1:9999").allowed


def test_web_guard_blocks_dns_rebinding_host():
    assert not guard(host="evil.example:8566").allowed


def test_web_guard_requires_token():
    assert not guard(cookie=None).allowed
    assert not guard(cookie="wrong").allowed
    assert not guard(path="/ws", origin=None).allowed


def test_web_guard_launch_link_sets_cookie_once():
    verdict = guard(path="/", origin=None, cookie=None, query_token=TOKEN)
    assert verdict.allowed and verdict.set_cookie
    assert not guard(path="/ws", cookie=None, query_token=TOKEN).allowed  # token only accepted on the page



@pytest.mark.asyncio
async def test_infrastructure_kept_out_of_person_findings(jordan):
    backend, folder = jordan
    subject = backend.subjects[folder]
    subject.findings += [
        Finding(kind="subdomain", value=f"h{i}.lee.dev", url=None, confidence=0.5, sources=["subfinder"],
                raw_ref=None, id=finding_id("subdomain", f"h{i}.lee.dev"), attributes={}, seed_facts=["f2"])
        for i in range(3)
    ]
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        assert len(rows(app, "findings")) == 2
        assert "plus 3 infrastructure results" in str(app.screen.query_one("#filter-line", Static).render())
        app.screen.query_one("#findings").focus()
        for _ in range(4):
            await pilot.press("f")
        assert [r[1] for r in rows(app, "findings")] == ["subdomain: h0.lee.dev", "subdomain: h1.lee.dev", "subdomain: h2.lee.dev"]
        await pilot.press("n")  # verdicts don't apply to infrastructure
        assert backend.verdicts == []


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(120, 40), (46, 32)])
async def test_arrows_cross_pane_edges_and_tab_still_works(jordan, size):
    backend, folder = jordan
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=size) as pilot:
        screen = app.screen
        tabs = screen.query_one(TabbedContent)
        tab_bar = tabs.query_one(Tabs)
        facts = screen.query_one("#facts", DataTable)
        assert tabs.active == "tab-findings"
        assert screen.focused is facts
        await pilot.press("down")
        assert facts.cursor_row == 1 and screen.focused is facts
        await pilot.press("right")
        assert screen.focused.id == "tools"
        title = screen.query_one("#tools-pane .pane-title")
        assert title.styles.color == Color.parse(app.get_css_variables()["accent"])
        assert title.styles.text_style.bold
        assert not screen.query_one("#facts-pane .pane-title").styles.text_style.bold
        await pilot.press("left", "down", "down", "down")
        assert screen.focused is tab_bar
        await pilot.press("right", "right", "left")
        assert tabs.active == "tab-profile"
        await pilot.press("left")
        assert tabs.active == "tab-findings"
        assert tabs.get_tab("tab-findings").styles.color == Color.parse(app.get_css_variables()["accent"])
        await pilot.press("down")
        assert screen.focused.id == "findings"
        await pilot.press("down", "up")
        assert screen.focused.id == "findings"
        await pilot.press("up", "up")
        assert screen.focused is facts
        await pilot.press("tab")
        assert screen.focused.id == "tools"
        await pilot.press("shift+tab")
        assert screen.focused is facts
        await pilot.press("right", "down")
        assert screen.focused is tab_bar


@pytest.mark.asyncio
async def test_arrows_stay_in_dialog_widgets(jordan):
    backend, folder = jordan
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test() as pilot:
        await pilot.press("a", "a", "c", "left", "b")
        field = app.screen.query_one("#value", Input)
        assert field.has_focus and field.value == "abc"
        select = app.screen.query_one(Select)
        select.focus()
        await pilot.press("enter", "down", "enter")
        assert select.value == "username"


@pytest.mark.asyncio
async def test_tools_render_semantic_theme_styles(jordan):
    backend, folder = jordan
    app = Sn00pApp(backend=backend, subject_dir=folder)
    states = [
        ("running", "", "… running", "primary"),
        ("ok", "", "✓ done", "success"),
        ("partial", "", "◐ partial", "warning"),
        ("failed", "", "✗ failed", "error"),
        ("timeout", "", "⧗ timed out", "warning"),
        ("skipped", "not installed: test", "– not installed", "warning"),
        ("skipped", "", "– skipped", "muted"),
        ("unavailable", "", "– unavailable", "muted"),
        ("interrupted", "", "– cancelled", "muted"),
    ]
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app.screen
        table = screen.query_one("#tools", DataTable)
        for index, (state, note, label, color) in enumerate(states):
            screen.on_tool_event(ToolEvent(f"tool{index}", "f1", state, note), history=True)
            cell = table.get_cell(f"f1:tool{index}", "state")
            assert isinstance(cell, Text) and cell.plain == label
            if color == "muted":
                assert cell.style == screen.get_component_rich_style("tool-state-muted")
                assert cell.style.color is not None
            else:
                assert cell.style.color == Color.parse(app.get_css_variables()[color]).rich_color


@pytest.mark.asyncio
async def test_elapsed_time_ticks_and_each_tool_reports_findings(jordan, monkeypatch):
    backend, folder = jordan
    started, first_done, finish = asyncio.Event(), asyncio.Event(), asyncio.Event()
    clock = [102.0]
    monkeypatch.setattr(workspace, "monotonic", lambda: clock[0])

    async def run_fact(folder, fact_id, on_event):
        on_event(ToolEvent("maigret", fact_id, "running", "", 0, 900, total=3))
        on_event(ToolEvent("sherlock", fact_id, "running", "", 44, 600, total=3))
        started.set()
        await first_done.wait()
        backend.subjects[folder].findings.append(account("https://example.net/jordan", ["f1"]))
        on_event(ToolEvent("sherlock", fact_id, "ok", "", new_findings=1))
        await finish.wait()
        on_event(ToolEvent("maigret", fact_id, "ok", "", new_findings=0))
        on_event(ToolEvent("holehe", fact_id, "skipped", "", total=3))

    backend.run_fact = run_fact
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        screen = app.screen
        notices = []
        monkeypatch.setattr(screen, "notify", lambda message, **kwargs: notices.append(message))
        progress = screen.query_one("#run-progress", Static)
        assert not progress.display
        await pilot.press("r")
        await asyncio.wait_for(started.wait(), timeout=2)
        assert "running 2 of 3 · maigret 1:42 · sherlock 0:58" in str(progress.render())
        assert "1:42 of 15:00" in str(progress.render())
        clock[0] += 1
        await pilot.pause(1.1)
        assert rows(app, "tools")[0][3] == "1:43"
        first_done.set()
        await pilot.pause()
        assert "+1 from sherlock" in notices
        assert any("example.net/jordan" in row[1] for row in rows(app, "findings"))
        assert "running 1 of 3" in str(progress.render())
        finish.set()
        await app.workers.wait_for_complete([w for w in app.workers if w.group == "runs"])
        assert progress.display and "done · 2 ok, 1 skipped" in str(progress.render())
        await pilot.pause(3.1)
        assert not progress.display


@pytest.mark.asyncio
async def test_engine_backend_streams_new_findings_with_manifest_timeout(tmp_path, monkeypatch):
    from sn00p import engine
    from sn00p.store import load_subject
    from sn00p.tools.runner import RunEvent

    monkeypatch.setenv("SN00P_HOME", str(tmp_path / "home"))
    backend = EngineBackend(tmp_path)
    folder = backend.create_subject("Fixture subject")
    fact = backend.add_fact(folder, "name", "Fixture subject")
    finding = account("https://example.org/fixture", [])
    monkeypatch.setattr(engine, "plan_run", lambda *args: ([object(), object()], []))

    async def run_tools(planned, options, handle, emit):
        for tool, mode in [("maigret", "default"), ("sherlock", "second")]:
            emit(RunEvent(tool, "start", None, mode=mode))
            handle.findings.append(finding)
            status = ToolStatus(tool, "ok", "", 0)
            handle.statuses.append(status)
            emit(RunEvent(tool, "done", status, mode=mode))
            assert [item.id for item in load_subject(folder).findings] == [finding.id]

    monkeypatch.setattr(engine, "run_tools", run_tools)
    events = []
    await backend.run_fact(folder, fact.id, events.append)
    assert [event.new_findings for event in events] == [None, 1, None, 0]
    assert all(event.total == 2 for event in events)
    assert events[0].started_at is not None and events[0].timeout_s == 900
    assert events[2].mode == "second"
    assert len(load_subject(folder).runs) == 1


@pytest.mark.asyncio
async def test_profile_reacts_to_verdict_keys_and_has_exact_empty_copy(jordan, monkeypatch):
    backend, folder = jordan
    subject = backend.subjects[folder]
    subject.facts.clear()
    opened = []
    monkeypatch.setattr(workspace.webbrowser, "open", lambda url, **kwargs: opened.append(url))
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(46, 32)) as pilot:
        screen = app.screen
        assert PROFILE_EMPTY in str(screen.query_one("#profile-empty", Static).render())
        await pilot.press("down", "down", "y", "up", "right", "down")
        assert screen.focused.id == "profile"
        assert ["Names", "Jordan Lee", "github.com"] in rows(app, "profile")
        photos = account("https://photos.example/jordan", [], image=["https://photos.example/j.png"])
        subject.findings.append(photos)
        subject.verdicts[photos.id] = "confirmed"
        screen.reload()
        index = next(index for index, row in enumerate(rows(app, "profile")) if row[0] == "Photos")
        screen.query_one("#profile", DataTable).move_cursor(row=index, column=1)
        await pilot.press("o")
        assert opened == ["https://photos.example/j.png"]


@pytest.mark.asyncio
async def test_web_toggle_waits_for_launch_and_stops_on_second_key_and_exit(jordan, monkeypatch):
    backend, folder = jordan
    launched, stopped, opened, notices = [], [], [], []
    launch = "http://127.0.0.1:8567/?token=fake-secret"
    monkeypatch.setattr("sn00p.tools._windows_job.process_job", lambda pid: nullcontext())

    async def spawn(*argv, **kwargs):
        async def wait():
            return 0

        process = SimpleNamespace(
            pid=123, stdout=asyncio.StreamReader(), returncode=None, wait=wait, terminate=lambda: None,
        )
        launched.append((argv, process))
        return process

    async def kill(process, job):
        stopped.append(process)
        process.returncode = 0
        process.stdout.feed_eof()

    monkeypatch.setattr(web.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(web, "_kill_process_tree", kill)
    def open_browser(url, **kwargs):
        opened.append(url)
        return True

    monkeypatch.setattr(workspace.webbrowser, "open", open_browser)

    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test(size=(120, 40)) as pilot:
        monkeypatch.setattr(app.screen, "notify", lambda message, **kwargs: notices.append(message))
        await pilot.press("w")
        assert len(launched) == 1 and not opened
        args, first = launched[0]
        assert args == (sys.executable, "-m", "sn00p", "tui", "--web", "--subject", str(folder))
        first.stdout.feed_data(f"other output\n  {launch}\n".encode())
        await app.workers.wait_for_complete()
        assert opened == [launch]
        assert notices[-1] == "web workspace at http://127.0.0.1:8567/ · press w again to stop"
        await pilot.press("w")
        await app.workers.wait_for_complete()
        assert stopped == [first]
        await pilot.press("w")
        second = launched[1][1]
        second.stdout.feed_data(f"{launch}\n".encode())
        await app.workers.wait_for_complete()
        second.returncode = 0
    assert stopped == [first, second]


@pytest.mark.asyncio
async def test_subject_refresh_picks_up_external_changes(jordan):
    backend, folder = jordan
    folder.mkdir()
    (folder / "subject.json").touch()
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test() as pilot:
        await pilot.press("down", "down", "down", "down", "down", "down")
        screen = app.screen
        selected = screen.cursor_key("findings")
        assert selected == finding_id("account", "https://reddit.com/user/jlee_dev")
        subject = backend.subjects[folder]
        backend.subjects[folder] = replace(
            subject, label="Changed in the browser",
            findings=[*subject.findings, account("https://example.net/jlee_dev", ["f3"])],
        )
        pending = folder / "subject.new"
        pending.write_text("changed", encoding="utf-8")
        pending.replace(folder / "subject.json")
        await pilot.pause(2.1)
        assert "Changed in the browser" in str(screen.query_one("#bar", Static).render())
        assert screen.cursor_key("findings") == selected


@pytest.mark.asyncio
async def test_update_notice_shows_in_the_top_bar(jordan):
    backend, folder = jordan
    backend.notice = "sn00p 0.2.0 is out · run sn00p update"
    app = Sn00pApp(backend=backend, subject_dir=folder)
    async with app.run_test() as pilot:
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert backend.notice in str(app.screen.query_one("#bar", Static).render())
        await pilot.press("escape")
        assert backend.notice in str(app.screen.query_one("#bar", Static).render())
