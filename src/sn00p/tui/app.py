"""sn00p's terminal UI: subjects, facts, tool runs, findings, leads, links, credits."""

from __future__ import annotations

import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.coordinate import Coordinate
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, DataTable, Footer, Input, Label, Select, Static, TabbedContent, TabPane

from sn00p.detect import detect
from sn00p.findings import INFRASTRUCTURE_LABELS, is_infrastructure
from sn00p.leads import Lead, leads_for
from sn00p.models import Fact, Finding, Subject
from sn00p.scoring import Match, score_finding
from sn00p.tui.backend import FACT_KINDS, Backend, EngineBackend, ToolEvent

LEVELS = {
    "strong": ("●●●", "strong", "bold"),
    "possible": ("●●○", "possible", ""),
    "unverified": ("●○○", "unverified", "dim"),
}
LEVEL_ORDER = {"strong": 0, "possible": 1, "unverified": 2}
STATES = {
    "running": "⟳ running",
    "ok": "✓ done",
    "partial": "◐ partial",
    "failed": "✗ failed",
    "timeout": "✗ timed out",
    "skipped": "– skipped",
    "unavailable": "– not on this OS",
    "interrupted": "■ stopped",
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

    def __init__(self, message: str, confirm: str, cancel: str = "Cancel") -> None:
        super().__init__()
        self.message, self.confirm, self.cancel = message, confirm, cancel

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(self.message)
            with Horizontal(classes="dialog-buttons"):
                yield Button(self.cancel, id="cancel")
                yield Button(self.confirm, id="confirm", variant="primary")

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


class SubjectListScreen(Screen):
    BINDINGS = [
        Binding("n", "new", "New subject"),
        Binding("q", "app.quit", "Quit"),
    ]

    def compose(self) -> ComposeResult:
        yield Static("sn00p · subjects", id="bar")
        yield DataTable(id="subjects", cursor_type="row")
        yield Static("No subjects yet. Press n to start one.", id="subjects-empty", classes="empty")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#subjects", DataTable).add_columns("Subject", "Facts", "Findings", "Folder")
        self.refresh_list()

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


# ---------------------------------------------------------------- one subject


class SubjectScreen(Screen):
    BINDINGS = [
        Binding("a", "add_fact", "Add fact"),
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

    @property
    def backend(self) -> Backend:
        return self.app.backend

    def compose(self) -> ComposeResult:
        yield Static("", id="bar")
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
        self.query_one("#findings", DataTable).add_columns("Match", "Finding", "Why", "Verdict")
        self.query_one("#leads", DataTable).add_columns("Lead", "Found on", "Match there")
        self.query_one("#links", DataTable).add_columns("For", "Site", "Tags", "Link")
        self.query_one("#credits", DataTable).add_columns("Name", "By", "License", "Source")
        self.reload()
        self.load_tool_history()
        if self.ask_first_fact:
            self.action_add_fact()

    # ------------------------------------------------------------ data → tables

    def reload(self) -> None:
        self.subject = self.backend.load(self.folder)
        subject = self.subject
        # Infrastructure (subdomains, IPs…) isn't about the person: no scores, no verdicts.
        self.matches = {f.id: score_finding(f, subject) for f in subject.findings if not is_infrastructure(f)}
        self.leads = leads_for(subject)
        self.refresh_bar()
        self.fill_facts()
        self.fill_findings()
        self.fill_leads()
        self.load_links()

    def refresh_bar(self) -> None:
        subject = self.subject
        active = "on" if subject.active else "off"
        self.query_one("#bar", Static).update(Text.assemble(
            ("sn00p · ", "dim"), (subject.label, "bold"),
            ("   active mode: ", "dim"), active, ("   proxy: ", "dim"), self.backend.proxy_label(),
        ))

    def fill_facts(self) -> None:
        table = self.query_one("#facts", DataTable)
        keep = table.cursor_row
        table.clear()
        for fact in self.subject.facts:
            table.add_row(fact.kind, fact.value, "you" if fact.source == "user" else "lead", key=fact.id)
        table.display = bool(self.subject.facts)
        self.query_one("#facts-empty").display = not self.subject.facts
        if self.subject.facts:
            table.move_cursor(row=min(keep, len(self.subject.facts) - 1))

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
            if rows:
                table.move_cursor(row=min(keep, min(len(rows), INFRASTRUCTURE_ROWS) - 1))
                self.show_detail(rows[table.cursor_row])
            else:
                self.query_one("#detail", Static).update("")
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
        if rows:
            table.move_cursor(row=min(keep, len(rows) - 1))
            self.show_detail(rows[table.cursor_row])
        else:
            self.query_one("#detail", Static).update("")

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
        table.display = bool(self.leads)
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
            for status in record.statuses:
                self.on_tool_event(ToolEvent(status.tool, record.fact_id, status.state, status.message))

    def on_tool_event(self, event: ToolEvent) -> None:
        table = self.query_one("#tools", DataTable)
        facts = {fact.id: fact for fact in self.subject.facts}
        key = f"{event.fact_id}:{event.tool}"
        for_text = facts[event.fact_id].value if event.fact_id in facts else "removed fact"
        state = Text(STATES.get(event.state, event.state), style="dim" if event.state in {"skipped", "unavailable"} else "")
        note = event.message
        if note.startswith("not installed"):
            note = "not installed · select the fact, press i"
        if key in table.rows:
            table.update_cell(key, "state", state)
            table.update_cell(key, "note", note, update_width=True)
        else:
            table.add_row(event.tool, for_text, state, note, key=key)
        table.display = True
        self.query_one("#tools-empty").display = False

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
        focus = self.focused_id()
        if action == "verdict":
            return focus == "findings" and self.filter != "infrastructure"
        if action == "add_lead":
            return focus == "leads"
        if action in {"rerun", "remove_fact", "install"}:
            return focus == "facts"
        if action == "open":
            return focus in {"findings", "links"}
        if action == "cycle_filter":
            return self.query_one("#tabs", TabbedContent).active == "tab-findings"
        return True

    def on_descendant_focus(self) -> None:
        self.refresh_bindings()

    # ------------------------------------------------------------ actions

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
        events: list[ToolEvent] = []

        def relay(event: ToolEvent) -> None:
            events.append(event)
            self.on_tool_event(event)

        self.notify(f"Checking {fact_label(fact)}…", timeout=3)
        await self.backend.run_fact(self.folder, fact.id, relay)
        before = len(self.subject.findings)
        self.reload()
        if not events:
            self.notify(
                f"No tools take a {fact.kind}. sn00p uses it to check matches, and the Links tab has sites to search."
            )
            return
        new = len(self.subject.findings) - before
        self.notify(f"Done with {fact_label(fact)}: {new} new finding{'s' if new != 1 else ''}.")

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

    def on_mount(self) -> None:
        self.push_screen(SubjectListScreen())
        if self.subject_dir is not None:
            self.push_screen(SubjectScreen(self.subject_dir))
