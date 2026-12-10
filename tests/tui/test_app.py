from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest
from textual.widgets import DataTable, Input, Static

from sn00p.findings import finding_id
from sn00p.models import Credit, Fact, Finding, LauncherLink, Subject
from sn00p.tui import WEB_HOST, web_command
from sn00p.tui.app import ConfirmScreen, SubjectListScreen, SubjectScreen, Sn00pApp, check_fact
from sn00p.tui.backend import ToolEvent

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
