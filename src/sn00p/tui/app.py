"""sn00p's terminal UI: subjects, facts, tool runs, findings, leads, links, credits."""

from __future__ import annotations

import asyncio
import webbrowser
from collections import Counter
from dataclasses import replace
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from rich.style import Style
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.coordinate import Coordinate
from textual.screen import ModalScreen, Screen
from textual.timer import Timer
from textual.widgets import Button, DataTable, Footer, Input, Label, Select, Static, TabbedContent, TabPane, Tabs

from sn00p.config import Config, update_setting
from sn00p.detect import detect
from sn00p.findings import INFRASTRUCTURE_LABELS, is_infrastructure
from sn00p.leads import Lead, leads_for
from sn00p.models import Fact, Finding, Subject
from sn00p.profile import PROFILE_EMPTY, PROFILE_SECTIONS, build_profile
from sn00p.scoring import Match, score_finding
from sn00p.store import TrashUnavailableError
from sn00p.tui.backend import FACT_KINDS, Backend, EngineBackend, ToolEvent
from sn00p.tui.web import WebWorkspace

LEVELS = {
    "strong": ("●●●", "strong", "bold"),
    "possible": ("●●○", "possible", ""),
    "unverified": ("●○○", "unverified", "dim"),
}
LEVEL_ORDER = {"strong": 0, "possible": 1, "unverified": 2}
STATES = {
    "running": ("… running", "running"),
    "ok": ("✓ done", "done"),
    "partial": ("◐ partial", "warning"),
    "failed": ("✗ failed", "failed"),
    "timeout": ("⧗ timed out", "warning"),
    "not_installed": ("– not installed", "warning"),
    "skipped": ("– skipped", "muted"),
    "unavailable": ("– unavailable", "muted"),
    "interrupted": ("– cancelled", "muted"),
}
FILTERS = ["all", "strong", "confirmed", "rejected", "infrastructure"]
FILTER_LABELS = {
    "all": "everything except “not them”",
    "strong": "strong matches only",
    "confirmed": "marked “it's them”",
    "rejected": "marked “not them”",
    "infrastructure": "infrastructure: subdomains, IPs, lookalike domains, search links",
}
INFRASTRUCTURE_ROWS = 2000  # the rest are in report.json
# Kinds where a typed value can be checked before it's saved.
CHECKED_KINDS = {
    "email": "That doesn't look like an email address.",
    "ip": "That doesn't look like an IP address.",
    "phone": "Use the full number with country code, like +1 416 555 0100.",
    "domain": "That doesn't look like a domain, like example.com.",
    "url": "Use a full link starting with http:// or https://.",
    "crypto": "That doesn't look like a Bitcoin or Ethereum address.",
    "file": "No file at that path.",
}


def short_url(url: str) -> str:
    parts = urlsplit(url)
    if not parts.hostname:
        return url
    path = parts.path.rstrip("/")
    return (parts.hostname.removeprefix("www.") + path + (f"?{parts.query}" if parts.query else ""))


def level_text(match: Match) -> Text:
    dots, word, style = LEVELS[match.level]
    return Text(f"{dots} {word}", style=style)


def elapsed_time(seconds: float) -> str:
    minutes, seconds = divmod(int(max(0, seconds)), 60)
    return f"{minutes}:{seconds:02d}"


def finding_label(finding: Finding) -> str:
    return short_url(finding.url) if finding.url else f"{finding.kind}: {finding.value}"


def fact_label(fact: Fact) -> str:
    return f"{fact.kind} {fact.value}"


def check_fact(kind: str, value: str) -> tuple[str | None, str]:
    """Returns (kind to save, message). kind is None when the value can't be saved."""
    value = value.strip()
    if not value:
        return None, "Type what you know."
    detected = detect(value)
    if kind == "auto":
        hint = "" if not detected.hint else f" ({detected.hint.replace('use --type name', 'pick “name”')})"
        return detected.kind, f"Looks like: {detected.kind}{hint}"
    if kind in CHECKED_KINDS and detected.kind != kind:
        # A URL typed as a domain is still a domain lookup; accept the host.
        if not (kind == "domain" and detected.kind == "url"):
            return None, CHECKED_KINDS[kind]
    return kind, f"Saved as: {kind}"


# ---------------------------------------------------------------- dialogs


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, message: str, confirm: str, cancel: str = "Cancel", *, danger: bool = False) -> None:
        super().__init__()
        self.message, self.confirm, self.cancel, self.danger = message, confirm, cancel, danger

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(self.message, markup=False)
            with Horizontal(classes="dialog-buttons"):
                yield Button(self.cancel, id="cancel")
                yield Button(self.confirm, id="confirm", variant="error" if self.danger else "primary")

    def on_mount(self) -> None:
        self.query_one("#cancel", Button).focus()

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm")

    def action_cancel(self) -> None:
        self.dismiss(False)


class NewSubjectScreen(ModalScreen["str | None"]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label("Who or what are you looking into?")
            yield Input(placeholder="A name or label, like Jordan Lee or Acme Corp", id="label")
            yield Static("Enter to create · Esc to cancel", classes="muted")

    @on(Input.Submitted)
    def submitted(self, event: Input.Submitted) -> None:
        if event.value.strip():
            self.dismiss(event.value.strip())

    def action_cancel(self) -> None:
        self.dismiss(None)


class AddFactScreen(ModalScreen["tuple[str, str] | None"]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label("Add something you know")
            yield Select(
                [("Detect automatically", "auto"), *((kind, kind) for kind in FACT_KINDS)],
                value="auto", allow_blank=False, id="kind",
            )
            yield Input(placeholder="An email, username, phone, name, city…", id="value")
            yield Static("", id="check", classes="muted")
            yield Static("Enter to add · Esc to cancel", classes="muted")

    def on_mount(self) -> None:
        self.query_one("#value", Input).focus()

    def _check(self) -> tuple[str | None, str]:
        kind = self.query_one("#kind", Select).value
        return check_fact(str(kind), self.query_one("#value", Input).value)

    @on(Input.Changed)
    @on(Select.Changed)
    def changed(self) -> None:
        if self.query_one("#value", Input).value.strip():
            self.query_one("#check", Static).update(self._check()[1])
        else:
            self.query_one("#check", Static).update("")

    @on(Input.Submitted)
    def submitted(self) -> None:
        kind, message = self._check()
        if kind is None:
            self.query_one("#check", Static).update(Text(message, style="bold"))
            return
        self.dismiss((kind, self.query_one("#value", Input).value.strip()))

    def action_cancel(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- subjects list


def notice_parts(app: App) -> tuple:
    notice = getattr(app, "update_notice", None)
    if not notice:
        return ()
    return ("   ", (notice, Style(bold=True, color=app.current_theme.warning)))


class SubjectListScreen(Screen):
    BINDINGS = [
        Binding("n", "new", "New subject"),
        Binding("d", "delete", "Delete"),
        Binding("q", "app.quit", "Quit"),
    ]

    def compose(self) -> ComposeResult:
        yield Static("", id="bar")
        yield DataTable(id="subjects", cursor_type="row")
        yield Static("No subjects yet. Press n to start one.", id="subjects-empty", classes="empty")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#subjects", DataTable).add_columns("Subject", "Facts", "Findings", "Folder")
        self.refresh_bar()
        self.refresh_list()

    def refresh_bar(self) -> None:
        self.query_one("#bar", Static).update(Text.assemble(("sn00p · ", "dim"), "subjects", *notice_parts(self.app)))

    def on_screen_resume(self) -> None:
        self.refresh_list()

    def refresh_list(self) -> None:
        table = self.query_one("#subjects", DataTable)
        table.clear()
        rows = self.app.backend.list_subjects()
        for folder, label, facts, findings in rows:
            table.add_row(label, str(facts), str(findings), Text(folder.name, style="dim"), key=str(folder))
        table.display = bool(rows)
        self.query_one("#subjects-empty").display = not rows
        if rows:
            table.focus()

    @on(DataTable.RowSelected, "#subjects")
    def open_subject(self, event: DataTable.RowSelected) -> None:
        self.app.push_screen(SubjectScreen(Path(event.row_key.value)))

    def action_new(self) -> None:
        def create(label: str | None) -> None:
            if label:
                folder = self.app.backend.create_subject(label)
                self.app.push_screen(SubjectScreen(folder, ask_first_fact=True))

        self.app.push_screen(NewSubjectScreen(), create)

    def action_delete(self) -> None:
        table = self.query_one("#subjects", DataTable)
        if not table.row_count:
            return
        key = table.coordinate_to_cell_key(Coordinate(table.cursor_row, 0)).row_key
        folder = Path(key.value)
        try:
            subject = self.app.backend.subject_for_deletion(folder)
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.notify(str(error), severity="error")
            return

        def delete(confirmed: bool, *, permanent: bool = False) -> None:
            if not confirmed:
                return
            try:
                method = self.app.backend.delete_subject(folder, permanent=permanent, expected_id=subject.id)
            except TrashUnavailableError:
                self.app.push_screen(ConfirmScreen("No trash here. Delete for good?", confirm="Delete for good", danger=True),
                                     lambda confirmed: delete(confirmed, permanent=True))
            except (OSError, ValueError, KeyError, TypeError) as error:
                self.notify(str(error), severity="error")
            else:
                self.refresh_list()
                message = f"Moved “{subject.label}” to the trash." if method == "trash" else f"Deleted “{subject.label}”."
                self.notify(Text(message).markup)

        self.app.push_screen(ConfirmScreen(subject.deletion_prompt(), confirm="Move to trash", danger=True), delete)


# ---------------------------------------------------------------- one subject


class SubjectScreen(Screen):
    COMPONENT_CLASSES = {f"tool-state-{color}" for _, color in STATES.values()}

    BINDINGS = [
        Binding("a", "add_fact", "Add fact"),
        Binding("w", "web", "Web"),
        Binding("y", "verdict('confirmed')", "It's them"),
        Binding("n", "verdict('rejected')", "Not them"),
        Binding("u", "verdict('unreviewed')", "Undo"),
        Binding("enter", "add_lead", "Add lead", show=True, priority=False),
        Binding("o", "open", "Open"),
        Binding("r", "rerun", "Re-run"),
        Binding("d", "remove_fact", "Remove"),
        Binding("i", "install", "Install tools"),
        Binding("f", "cycle_filter", "Filter"),
        Binding("t", "toggle_active", "Active mode"),
        *(Binding(key, f"cross_pane('{key}')", show=False, priority=True)
          for key in ("left", "right", "up", "down")),
        Binding("escape,q", "back", "Back"),
    ]

    def __init__(self, folder: Path, ask_first_fact: bool = False) -> None:
        super().__init__()
        self.folder = folder
        self.ask_first_fact = ask_first_fact
        self.subject: Subject | None = None
        self.matches: dict[str, Match] = {}
        self.leads: list[Lead] = []
        self.filter = "all"
        self.running: dict[str, ToolEvent] = {}
        self.run_totals: dict[str, int] = {}
        self.run_states: dict[str, str] = {}
        self.running_facts: set[str] = set()
        self.progress_hide: Timer | None = None
        self.web_workspace: WebWorkspace | None = None
        self.web_lock = asyncio.Lock()
        self.subject_mtime: int | None = None

    @property
    def backend(self) -> Backend:
        return self.app.backend

    def compose(self) -> ComposeResult:
        yield Static("", id="bar")
        yield Static("", id="run-progress")
        with Horizontal(id="top"):
            with Vertical(id="facts-pane"):
                yield Label("Facts", classes="pane-title")
                yield DataTable(id="facts", cursor_type="row")
                yield Static("Add what you know: press a.", id="facts-empty", classes="empty")
            with Vertical(id="tools-pane"):
                yield Label("Tools", classes="pane-title")
                yield DataTable(id="tools", cursor_type="row")
                yield Static("Tools run here when you add a fact.", id="tools-empty", classes="empty")
        with TabbedContent(id="tabs"):
            with TabPane("Findings", id="tab-findings"):
                yield Static("", id="filter-line", classes="muted")
                yield DataTable(id="findings", cursor_type="row")
                yield Static(
                    "No findings yet. Add a fact and sn00p runs every tool that can use it.",
                    id="findings-empty", classes="empty",
                )
                yield Static("", id="detail")
            with TabPane("Profile", id="tab-profile"):
                yield DataTable(id="profile", cursor_type="row")
                yield Static(Text(PROFILE_EMPTY), id="profile-empty", classes="empty")
            with TabPane("Leads", id="tab-leads"):
                yield Static(
                    "Found on profiles. Nothing runs until you press Enter to add one as a fact.", classes="muted",
                )
                yield DataTable(id="leads", cursor_type="row")
                yield Static("No leads yet.", id="leads-empty", classes="empty")
            with TabPane("Links", id="tab-links"):
                yield Static(
                    "Sites from the OSINT Framework for each fact. o opens one. * = search for the value yourself.",
                    classes="muted",
                )
                yield DataTable(id="links", cursor_type="row")
            with TabPane("Credits", id="tab-credits"):
                yield Static("sn00p runs these open-source tools and links these sites. All credit to them.",
                             classes="muted")
                yield DataTable(id="credits", cursor_type="row")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#facts", DataTable).add_columns("Kind", "Value", "Added by")
        tools = self.query_one("#tools", DataTable)
        tools.add_column("Tool", key="tool")
        tools.add_column("For", key="for")
        tools.add_column("State", key="state")
        tools.add_column("Note", key="note")
        self.query_one("#profile", DataTable).add_columns("", "Confirmed", "From")
        self.query_one("#findings", DataTable).add_columns("Match", "Finding", "Why", "Verdict")
        self.query_one("#leads", DataTable).add_columns("Lead", "Found on", "Match there")
        self.query_one("#links", DataTable).add_columns("For", "Site", "Tags", "Link")
        self.query_one("#credits", DataTable).add_columns("Name", "By", "License", "Source")
        self.reload()
        self.load_tool_history()
        self.query_one("#run-progress").display = False
        self.set_interval(1, self.update_progress)
        self.set_interval(2, self.reload_if_changed)
        self.query_one("#facts", DataTable).focus()
        if self.ask_first_fact:
            self.action_add_fact()

    # ------------------------------------------------------------ data → tables

    def reload(self) -> None:
        self.subject_mtime = self.read_subject_mtime()
        self.subject = self.backend.load(self.folder)
        subject = self.subject
        # Infrastructure (subdomains, IPs…) isn't about the person: no scores, no verdicts.
        self.matches = {f.id: score_finding(f, subject) for f in subject.findings if not is_infrastructure(f)}
        self.leads = leads_for(subject)
        self.refresh_bar()
        self.fill_facts()
        self.fill_profile()
        self.fill_findings()
        self.fill_leads()
        self.load_links()

    def read_subject_mtime(self) -> int | None:
        try:
            return (self.folder / "subject.json").stat().st_mtime_ns
        except OSError:
            return None

    def reload_if_changed(self) -> None:
        mtime = self.read_subject_mtime()
        if mtime is not None and mtime != self.subject_mtime:
            self.reload()
            self.load_tool_history()

    def refresh_bar(self) -> None:
        subject = self.subject
        active = "on" if subject.active else "off"
        self.query_one("#bar", Static).update(Text.assemble(
            ("sn00p · ", "dim"), (subject.label, "bold"),
            ("   active mode: ", "dim"), active, ("   proxy: ", "dim"), self.backend.proxy_label(),
            *notice_parts(self.app),
        ))

    def fill_facts(self) -> None:
        table = self.query_one("#facts", DataTable)
        keep = table.cursor_row
        keep_key = self.cursor_key("facts")
        table.clear()
        for fact in self.subject.facts:
            table.add_row(fact.kind, fact.value, "you" if fact.source == "user" else "lead", key=fact.id)
        self.query_one("#facts-empty").display = not self.subject.facts
        if self.subject.facts:
            row = table.get_row_index(keep_key) if keep_key is not None and keep_key in table.rows else keep
            table.move_cursor(row=min(row, len(self.subject.facts) - 1))

    def fill_profile(self) -> None:
        table = self.query_one("#profile", DataTable)
        keep = table.cursor_coordinate
        table.clear()
        profile = build_profile(self.subject)
        self.query_one("#profile-empty").display = not profile.sections
        self.profile_urls: dict[int, str] = {}
        groups = [(PROFILE_SECTIONS[section], items) for section, items in profile.sections.items()]
        groups.extend(
            (f"To check · {PROFILE_SECTIONS[section].lower()}", items)
            for section, items in profile.to_check.items()
        )
        for title, items in groups:
            for index, item in enumerate(items):
                value = Text(item.value)
                if item.url:
                    value.stylize(Style(link=item.url, underline=True))
                    self.profile_urls[table.row_count, 1] = item.url
                sources = Text(", ").join(Text(source.label, style="dim") for source in item.sources)
                link = item.url or next((source.url for source in item.sources if source.url), None)
                if link:
                    self.profile_urls[table.row_count] = link
                table.add_row(Text(title if index == 0 else "", style="bold"), value, sources)
        if table.row_count:
            table.move_cursor(row=min(keep.row, table.row_count - 1))

    def visible_findings(self) -> list[Finding]:
        verdicts = self.subject.verdicts

        if self.filter == "infrastructure":
            rows = [f for f in self.subject.findings if is_infrastructure(f)]
            return sorted(rows, key=lambda f: (f.kind, f.value))

        def keep(finding: Finding) -> bool:
            if is_infrastructure(finding):
                return False
            verdict = verdicts.get(finding.id, "unreviewed")
            if self.filter == "all":
                return verdict != "rejected"
            if self.filter == "strong":
                return verdict != "rejected" and self.matches[finding.id].level == "strong"
            return verdict == self.filter

        rows = [f for f in self.subject.findings if keep(f)]
        return sorted(rows, key=lambda f: (
            verdicts.get(f.id) != "confirmed", LEVEL_ORDER[self.matches[f.id].level], finding_label(f),
        ))

    def fill_findings(self) -> None:
        table = self.query_one("#findings", DataTable)
        keep = table.cursor_row
        keep_key = self.cursor_key("findings")
        table.clear()
        rows = self.visible_findings()
        infra_total = sum(is_infrastructure(f) for f in self.subject.findings)
        if self.filter == "infrastructure":
            for finding in rows[:INFRASTRUCTURE_ROWS]:
                table.add_row(
                    Text(INFRASTRUCTURE_LABELS.get(finding.kind, finding.kind), style="dim"),
                    finding_label(finding), Text(", ".join(finding.sources), style="dim"), "", key=finding.id,
                )
            more = f" (first {INFRASTRUCTURE_ROWS}; all in report.json)" if len(rows) > INFRASTRUCTURE_ROWS else ""
            self.query_one("#filter-line", Static).update(
                f"Showing {len(rows):,} {FILTER_LABELS['infrastructure']}{more} · f to change"
            )
            self.query_one("#findings-empty").display = not rows
            self.query_one("#findings-empty", Static).update("No infrastructure results. Press f to change the filter.")
            self.restore_finding_cursor(table, rows[:INFRASTRUCTURE_ROWS], keep_key, keep)
            return
        for finding in rows:
            match = self.matches[finding.id]
            verdict = self.subject.verdicts.get(finding.id, "unreviewed")
            table.add_row(
                level_text(match),
                finding_label(finding),
                Text("; ".join(match.reasons), style="dim" if match.level == "unverified" else ""),
                {"confirmed": "it's them", "rejected": "not them"}.get(verdict, ""),
                key=finding.id,
            )
        total = len(self.subject.findings) - infra_total
        extra = f" · plus {infra_total:,} infrastructure results" if infra_total else ""
        self.query_one("#filter-line", Static).update(
            f"Showing {len(rows)} of {total}: {FILTER_LABELS[self.filter]}{extra} · f to change"
        )
        # The table stays visible (and focusable) when a filter empties it.
        self.query_one("#findings-empty").display = not rows
        self.query_one("#findings-empty", Static).update(
            "No findings yet. Add a fact and sn00p runs every tool that can use it."
            if not total else "Nothing matches this filter. Press f to change it."
        )
        self.restore_finding_cursor(table, rows, keep_key, keep)

    def restore_finding_cursor(self, table: DataTable, rows: list[Finding], key: str | None, index: int) -> None:
        if not rows:
            self.query_one("#detail", Static).update("")
            return
        row = table.get_row_index(key) if key is not None and key in table.rows else index
        table.move_cursor(row=min(row, len(rows) - 1))
        self.show_detail(rows[table.cursor_row])

    def fill_leads(self) -> None:
        table = self.query_one("#leads", DataTable)
        table.clear()
        by_id = {f.id: f for f in self.subject.findings}
        for index, lead in enumerate(self.leads):
            source = by_id.get(lead.from_finding)
            table.add_row(
                f"{lead.kind} {lead.value}",
                finding_label(source) if source else "",
                level_text(Match(lead.from_level, [], [])),
                key=str(index),
            )
        self.query_one("#leads-empty").display = not self.leads
        self.query_one("#tabs", TabbedContent).get_tab("tab-leads").label = (
            f"Leads ({len(self.leads)})" if self.leads else "Leads"
        )

    def show_detail(self, finding: Finding) -> None:
        match = self.matches.get(finding.id)
        facts = {fact.id: fact for fact in self.subject.facts}
        seeds = ", ".join(fact_label(facts[i]) for i in finding.seed_facts if i in facts) or "a removed fact"
        lines = Text()
        lines.append(finding_label(finding), style="bold")
        lines.append(f"\nFound by {', '.join(finding.sources)} from your {seeds}")
        if match is not None:
            lines.append("\nWhy: ")
            lines.append(level_text(match))
            lines.append(" — " + "; ".join(match.reasons))
        for key, values in finding.attributes.items():
            if values:
                shown = ", ".join(values[:4]) + (f" (+{len(values) - 4})" if len(values) > 4 else "")
                lines.append(f"\n{key}: ", style="dim")
                lines.append(shown)
        self.query_one("#detail", Static).update(lines)

    @on(DataTable.RowHighlighted, "#findings")
    def finding_highlighted(self, event: DataTable.RowHighlighted) -> None:
        finding = self.finding_by_key(event.row_key.value)
        if finding:
            self.show_detail(finding)

    def finding_by_key(self, key: str | None) -> Finding | None:
        return next((f for f in self.subject.findings if f.id == key), None)

    def load_tool_history(self) -> None:
        latest: dict[str, object] = {}
        for record in self.subject.runs:
            latest[record.fact_id] = record
        for record in latest.values():
            if record.fact_id in self.running_facts:
                continue
            for status in record.statuses:
                self.on_tool_event(ToolEvent(status.tool, record.fact_id, status.state, status.message), history=True)

    def on_tool_event(self, event: ToolEvent, *, history: bool = False) -> None:
        table = self.query_one("#tools", DataTable)
        facts = {fact.id: fact for fact in self.subject.facts}
        key = f"{event.fact_id}:{event.tool}"
        tool = event.tool
        if event.mode != "default":
            key += f":{event.mode}"
            tool += f" · {event.mode}"
        for_text = facts[event.fact_id].value if event.fact_id in facts else "removed fact"
        note = event.message
        status = event.state
        if note.startswith("not installed"):
            status = "not_installed"
            note = "select the fact, press i"
        label, color = STATES.get(status, (f"– {status}", "muted"))
        state = Text(label, style=self.get_component_rich_style(f"tool-state-{color}"))
        if event.state == "running":
            event = replace(event, started_at=monotonic() if event.started_at is None else event.started_at)
            self.running[key] = event
        if key in table.rows:
            table.update_cell(key, "state", state, update_width=True)
            table.update_cell(key, "note", note, update_width=True)
        else:
            table.add_row(tool, for_text, state, note, key=key)
        table.display = True
        self.query_one("#tools-empty").display = False
        if history:
            return
        if event.total is not None:
            self.run_totals[event.fact_id] = event.total
        self.run_states[key] = event.state
        if event.state != "running" and self.running.pop(key, None) is not None:
            count = event.new_findings
            notice = f"{event.tool} · {label}"
            if count is not None and event.state in {"ok", "partial"}:
                notice = f"+{count} from {event.tool}"
            self.notify(notice, timeout=3)
        self.update_progress()

    def update_progress(self) -> None:
        if not self.running:
            if self.running_facts and self.progress_hide is None:
                self.query_one("#run-progress").display = False
            return
        now = monotonic()
        table = self.query_one("#tools", DataTable)
        elapsed = sorted(
            ((key, event, now - event.started_at) for key, event in self.running.items()),
            key=lambda row: row[2], reverse=True,
        )
        labels = [f"running {len(elapsed)} of {max(sum(self.run_totals.values()), len(self.run_states))}"]
        for key, event, seconds in elapsed:
            time = elapsed_time(seconds)
            table.update_cell(key, "note", time, update_width=True)
            labels.append(f"{event.tool} {time}")
        progress = self.query_one("#run-progress", Static)
        _, longest, seconds = elapsed[0]
        if longest.timeout_s:
            filled = min(10, int(10 * max(0, seconds) / longest.timeout_s))
            bar = "█" * filled + "░" * (10 - filled)
            budget = f"{bar} {elapsed_time(seconds)} of {elapsed_time(longest.timeout_s)}"
            # Keep the elapsed/timeout label on screen when the tool list is wider than the pane.
            width = progress.content_size.width
            if width and len(" · ".join([*labels, budget])) > width:
                labels.insert(1, budget)
            else:
                labels.append(budget)
        progress.update(Text(" · ".join(labels), no_wrap=True, overflow="ellipsis"))
        progress.display = True

    def finish_progress(self) -> None:
        if not self.run_states:
            return
        counts = Counter(self.run_states.values())
        labels = {"ok": "ok", "partial": "partial", "failed": "failed", "timeout": "timed out",
                  "skipped": "skipped", "unavailable": "unavailable", "interrupted": "cancelled"}
        summary = ", ".join(f"{counts[state]} {label}" for state, label in labels.items() if counts[state])
        progress = self.query_one("#run-progress", Static)
        progress.update(Text(f"done · {summary}"))
        progress.display = True

        def hide() -> None:
            progress.display = False
            self.progress_hide = None

        self.progress_hide = self.set_timer(3, hide)

    @work(thread=True, exclusive=True, group="links")
    def load_links(self) -> None:
        subject = self.subject
        try:
            links = self.backend.links(subject, per_fact=25)
            credits = self.backend.credits(subject)
        except Exception as error:  # catalogue trouble must not break the screen
            self.app.call_from_thread(self.notify, f"Couldn't load links: {error}", severity="warning")
            return
        self.app.call_from_thread(self.fill_links, links, credits)

    def fill_links(self, links, credits) -> None:
        table = self.query_one("#links", DataTable)
        table.clear()
        self.link_urls = {}
        for index, (fact, link) in enumerate(links):
            tags = " ".join(t for t in (link.pricing, "signup" if link.registration else None,
                                        "active" if link.opsec == "active" else None) if t)
            shown = short_url(link.url) + ("" if link.filled else " *")
            table.add_row(fact.value, link.name, Text(tags, style="dim"), shown, key=str(index))
            self.link_urls[str(index)] = link.url
        table = self.query_one("#credits", DataTable)
        table.clear()
        for credit in credits:
            table.add_row(credit.name, credit.author, credit.license, Text(credit.url, style="dim"))

    # ------------------------------------------------------------ helpers

    def focused_id(self) -> str | None:
        return self.focused.id if self.focused else None

    def cursor_key(self, table_id: str) -> str | None:
        table = self.query_one(f"#{table_id}", DataTable)
        if not table.row_count:
            return None
        return table.coordinate_to_cell_key(Coordinate(table.cursor_row, 0)).row_key.value

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        if action == "cross_pane":
            return self.app.screen is self and self.arrow_target(parameters[0]) is not None
        if action == "web":
            return not self.app.is_web
        focus = self.focused_id()
        if action == "verdict":
            return focus == "findings" and self.filter != "infrastructure"
        if action == "add_lead":
            return focus == "leads"
        if action in {"rerun", "remove_fact", "install"}:
            return focus == "facts"
        if action == "open":
            return focus in {"findings", "links", "profile"}
        if action == "cycle_filter":
            return self.query_one("#tabs", TabbedContent).active == "tab-findings"
        return True

    def on_descendant_focus(self) -> None:
        focus = self.focused
        self.query_one("#facts-pane").set_class(self.focused_id() == "facts", "focused-pane")
        self.query_one("#tools-pane").set_class(self.focused_id() == "tools", "focused-pane")
        tabs = self.query_one("#tabs", TabbedContent)
        tabs.set_class(focus is not None and tabs in focus.ancestors, "focused-pane")
        self.refresh_bindings()

    def arrow_target(self, direction: str) -> DataTable | Tabs | None:
        focused = self.focused
        if isinstance(focused, Tabs):
            if direction == "up":
                return self.query_one("#facts", DataTable)
            if direction == "down":
                pane = self.query_one("#tabs", TabbedContent).active_pane
                return pane.query_one(DataTable) if pane else None
        if not isinstance(focused, DataTable):
            return None
        if focused.id in {"facts", "tools"}:
            # These row-cursor tables have horizontal scrolling disabled.
            if focused.id == "facts" and direction == "right":
                return self.query_one("#tools", DataTable)
            if focused.id == "tools" and direction == "left":
                return self.query_one("#facts", DataTable)
            if direction == "down" and focused.cursor_row >= focused.row_count - 1:
                return self.query_one("#tabs Tabs", Tabs)
        elif direction == "up" and focused.cursor_row == 0:
            return self.query_one("#tabs Tabs", Tabs)
        return None

    def action_cross_pane(self, direction: str) -> None:
        target = self.arrow_target(direction)
        if target is not None:
            target.focus()

    # ------------------------------------------------------------ actions

    @work(group="web")
    async def action_web(self) -> None:
        async with self.web_lock:
            workspace = self.web_workspace
            if workspace is not None:
                await workspace.stop()
                self.web_workspace = None
                self.notify("web workspace stopped", timeout=3)
                return
            workspace = self.web_workspace = WebWorkspace()
            try:
                launch = await workspace.start(self.folder)
                opened = await asyncio.to_thread(webbrowser.open, launch, new=2)
                if not opened:
                    raise OSError("Browser did not open.")
            except (OSError, ValueError, asyncio.TimeoutError):
                await workspace.stop()
                self.web_workspace = None
                self.notify("couldn't open the web workspace · press w to try again", severity="warning")
            else:
                address = launch.partition("?")[0]
                self.notify(f"web workspace at {address} · press w again to stop", timeout=5)

    async def on_unmount(self) -> None:
        if self.web_workspace is not None:
            await self.web_workspace.stop()

    def action_back(self) -> None:
        if len(self.app.screen_stack) > 2:
            self.app.pop_screen()
        else:
            self.app.switch_screen(SubjectListScreen())

    def action_add_fact(self) -> None:
        def added(result: tuple[str, str] | None) -> None:
            if not result:
                return
            kind, value = result
            try:
                fact = self.backend.add_fact(self.folder, kind, value)
            except ValueError as error:
                self.notify(str(error), severity="error")
                return
            self.reload()
            self.start_checks(fact)

        self.app.push_screen(AddFactScreen(), added)

    def start_checks(self, fact: Fact) -> None:
        missing = self.backend.missing_tools(fact.kind, self.subject.active)
        if not missing:
            self.run_fact(fact)
            return

        def decided(install: bool) -> None:
            if install:
                self.install_then_run(missing, fact)
            else:
                self.run_fact(fact)

        names = ", ".join(missing)
        self.app.push_screen(ConfirmScreen(
            f"{len(missing)} tool{'s' if len(missing) > 1 else ''} can check this {fact.kind} "
            f"but {'aren’t' if len(missing) > 1 else 'isn’t'} installed yet: {names}.\n\n"
            "Install now? Each one goes in its own folder and doesn't touch the rest of your system.",
            confirm="Install", cancel="Not now",
        ), decided)

    @work(thread=True, group="install")
    def install_then_run(self, names: list[str], fact: Fact | None) -> None:
        def progress(line: str) -> None:
            self.app.call_from_thread(self.notify, line, timeout=4)

        self.backend.install_tools(names, progress)
        if fact is not None:
            self.app.call_from_thread(self.run_fact, fact)

    @work(group="runs")
    async def run_fact(self, fact: Fact) -> None:
        if fact.id in self.running_facts:
            return
        if not self.running_facts:
            self.run_states.clear()
            self.run_totals.clear()
            if self.progress_hide is not None:
                self.progress_hide.stop()
                self.progress_hide = None
                self.query_one("#run-progress").display = False
        self.running_facts.add(fact.id)

        def relay(event: ToolEvent) -> None:
            self.on_tool_event(event)
            if event.new_findings:
                self.reload()

        try:
            await self.backend.run_fact(self.folder, fact.id, relay)
            self.reload()
        finally:
            self.running_facts.remove(fact.id)
            for event in list(self.running.values()):
                if event.fact_id == fact.id:
                    self.on_tool_event(replace(event, state="interrupted"))
            if not self.running_facts:
                self.finish_progress()
        if not any(key.startswith(f"{fact.id}:") for key in self.run_states):
            self.notify(
                f"No tools take a {fact.kind}. sn00p uses it to check matches, and the Links tab has sites to search."
            )

    def action_verdict(self, verdict: str) -> None:
        key = self.cursor_key("findings")
        if key is None:
            return
        self.backend.set_verdict(self.folder, key, verdict)
        self.reload()

    def action_cycle_filter(self) -> None:
        self.filter = FILTERS[(FILTERS.index(self.filter) + 1) % len(FILTERS)]
        self.fill_findings()

    @on(DataTable.RowSelected, "#leads")
    def lead_selected(self, event: DataTable.RowSelected) -> None:
        self.add_lead(int(event.row_key.value))

    def action_add_lead(self) -> None:
        key = self.cursor_key("leads")
        if key is not None:
            self.add_lead(int(key))

    def add_lead(self, index: int) -> None:
        lead = self.leads[index]
        fact = self.backend.add_lead(self.folder, lead.kind, lead.value, lead.from_finding)
        self.reload()
        self.start_checks(fact)

    @on(DataTable.RowSelected, "#links")
    def link_selected(self, event: DataTable.RowSelected) -> None:
        webbrowser.open(self.link_urls[event.row_key.value], new=2)

    def action_open(self) -> None:
        focus = self.focused_id()
        if focus == "findings":
            finding = self.finding_by_key(self.cursor_key("findings"))
            if finding and finding.url:
                webbrowser.open(finding.url, new=2)
        elif focus == "links":
            key = self.cursor_key("links")
            if key is not None:
                webbrowser.open(self.link_urls[key], new=2)
        elif focus == "profile":
            url = self.profile_urls.get(self.query_one("#profile", DataTable).cursor_row)
            if url:
                webbrowser.open(url, new=2)

    def selected_fact(self) -> Fact | None:
        key = self.cursor_key("facts")
        return next((f for f in self.subject.facts if f.id == key), None)

    def action_rerun(self) -> None:
        fact = self.selected_fact()
        if fact:
            self.start_checks(fact)

    def action_install(self) -> None:
        fact = self.selected_fact()
        if not fact:
            return
        missing = self.backend.missing_tools(fact.kind, self.subject.active)
        if not missing:
            self.notify(f"Every tool for {fact.kind} is installed.")
            return
        self.install_then_run(missing, None)

    def action_remove_fact(self) -> None:
        fact = self.selected_fact()
        if not fact:
            return

        def decided(remove: bool) -> None:
            if remove:
                self.backend.remove_fact(self.folder, fact.id)
                self.reload()

        self.app.push_screen(ConfirmScreen(
            f"Remove {fact_label(fact)}?\n\nIts findings stay, but it stops counting as evidence for matches.",
            confirm="Remove",
        ), decided)

    def action_toggle_active(self) -> None:
        if self.subject.active:
            self.backend.set_active(self.folder, False)
            self.reload()
            return

        def decided(turn_on: bool) -> None:
            if turn_on:
                self.backend.set_active(self.folder, True)
                self.reload()

        self.app.push_screen(ConfirmScreen(
            "Active mode adds checks that contact the target directly, like DNS brute force on their "
            "domain or account-recovery lookups. The target may be able to notice.\n\n"
            "Turn it on for this subject? It applies to the next checks you run.",
            confirm="Turn on",
        ), decided)


# ---------------------------------------------------------------- app


class Sn00pApp(App):
    CSS_PATH = "sn00p.tcss"
    TITLE = "sn00p"

    def __init__(self, backend: Backend | None = None, subject_dir: Path | None = None) -> None:
        super().__init__()
        self.backend = backend or EngineBackend()
        self.subject_dir = subject_dir
        theme = Config.load().theme
        if theme is not None and theme in self.available_themes:
            self.theme = theme

    def watch_theme(self, old_theme: str, theme: str) -> None:
        if self.is_running and old_theme != theme:
            try:
                update_setting("theme", theme)
            except (OSError, ValueError):
                self.notify(
                    "Could not save the theme. Check that the settings file is writable.", severity="warning",
                )

    update_notice: str | None = None

    def on_mount(self) -> None:
        self.push_screen(SubjectListScreen())
        if self.subject_dir is not None:
            self.push_screen(SubjectScreen(self.subject_dir))
        self.check_for_update()

    @work(thread=True, group="update-check")
    def check_for_update(self) -> None:
        # At most one short request a day; skipped when a proxy is set or checks are off.
        try:
            notice = self.backend.update_notice()
        except Exception:
            return
        if notice:
            self.call_from_thread(self.show_update_notice, notice)

    def show_update_notice(self, notice: str) -> None:
        self.update_notice = notice
        for screen in self.screen_stack:
            if isinstance(screen, (SubjectListScreen, SubjectScreen)) and screen.is_mounted:
                screen.refresh_bar()
