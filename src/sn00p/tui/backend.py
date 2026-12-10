"""Everything the TUI needs from the rest of sn00p, behind one small surface.

The screens only talk to a `Backend`, so tests can swap in a fake one and the
UI never reaches into the store, runner or catalogue directly.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Protocol

from sn00p.models import Credit, Fact, LauncherLink, Subject, Verdict

# Kinds a person can enter, in the order the "add fact" picker shows them.
FACT_KINDS = [
    "username", "email", "name", "phone", "domain", "url", "location",
    "ip", "company", "crypto", "file", "vehicle",
]


@dataclass(frozen=True)
class ToolEvent:
    """One line of the Tools panel changing."""
    tool: str
    fact_id: str
    state: str  # "running", "ok", "partial", "failed", "timeout", "skipped", "unavailable", "interrupted"
    message: str
    started_at: float | None = None  # monotonic seconds
    timeout_s: float | None = None
    mode: str = "default"
    total: int | None = None
    new_findings: int | None = None


class Backend(Protocol):
    def cases_dir(self) -> Path: ...
    def list_subjects(self) -> list[tuple[Path, str, int, int]]: ...
    def create_subject(self, label: str) -> Path: ...
    def load(self, subject_dir: Path) -> Subject: ...
    def subject_for_deletion(self, subject_dir: Path) -> Subject: ...
    def delete_subject(self, subject_dir: Path, *, permanent: bool, expected_id: str) -> str: ...
    def add_fact(self, subject_dir: Path, kind: str, value: str) -> Fact: ...
    def remove_fact(self, subject_dir: Path, fact_id: str) -> None: ...
    def add_lead(self, subject_dir: Path, kind: str, value: str, from_finding: str) -> Fact: ...
    def set_verdict(self, subject_dir: Path, finding_id: str, verdict: Verdict) -> None: ...
    def set_active(self, subject_dir: Path, active: bool) -> None: ...
    def proxy_label(self) -> str: ...
    def update_notice(self) -> str | None: ...
    def missing_tools(self, kind: str, active: bool) -> list[str]: ...
    def install_tools(self, names: list[str], progress: Callable[[str], None]) -> list[str]: ...
    async def run_fact(self, subject_dir: Path, fact_id: str, on_event: Callable[[ToolEvent], None]) -> None: ...
    def links(self, subject: Subject, per_fact: int) -> list[tuple[Fact, LauncherLink]]: ...
    def credits(self, subject: Subject) -> list[Credit]: ...


class EngineBackend:
    """The real backend: subject store, tool installer, engine and catalogue."""

    def __init__(self, cases_dir: Path | None = None) -> None:
        self._cases_dir = cases_dir
        self._catalogue = None

    def cases_dir(self) -> Path:
        if self._cases_dir is None:
            from sn00p.config import Config
            from sn00p.paths import default_cases_dir

            self._cases_dir = Config.load().cases_dir or default_cases_dir()
        self._cases_dir.mkdir(parents=True, exist_ok=True)
        return self._cases_dir

    def list_subjects(self) -> list[tuple[Path, str, int, int]]:
        from sn00p.store import list_subjects

        summaries = sorted(list_subjects(self.cases_dir()), key=lambda s: s.updated_at, reverse=True)
        return [(s.dir, s.label, s.fact_count, s.finding_count) for s in summaries]

    def create_subject(self, label: str) -> Path:
        from sn00p.store import create_subject

        return create_subject(label, self.cases_dir())[1]

    def load(self, subject_dir: Path) -> Subject:
        from sn00p.store import load_subject

        return load_subject(subject_dir)

    def subject_for_deletion(self, subject_dir: Path) -> Subject:
        from sn00p.store import subject_for_deletion

        return subject_for_deletion(subject_dir, cases_dir=self.cases_dir())

    def delete_subject(self, subject_dir: Path, *, permanent: bool, expected_id: str) -> str:
        from sn00p.store import delete_subject

        return delete_subject(subject_dir, permanent=permanent, cases_dir=self.cases_dir(), expected_id=expected_id)

    def add_fact(self, subject_dir: Path, kind: str, value: str) -> Fact:
        from sn00p.engine import add_fact

        return add_fact(subject_dir, kind, value)

    def remove_fact(self, subject_dir: Path, fact_id: str) -> None:
        from sn00p.engine import remove_fact

        remove_fact(subject_dir, fact_id)

    def add_lead(self, subject_dir: Path, kind: str, value: str, from_finding: str) -> Fact:
        from sn00p.leads import Lead
        from sn00p.store import add_lead

        return add_lead(subject_dir, Lead(kind, value, from_finding, "unverified"))

    def set_verdict(self, subject_dir: Path, finding_id: str, verdict: Verdict) -> None:
        from sn00p.engine import set_verdict

        set_verdict(subject_dir, finding_id, verdict)

    def set_active(self, subject_dir: Path, active: bool) -> None:
        from sn00p.store import update_subject

        def apply(subject: Subject) -> None:
            subject.active = active

        update_subject(subject_dir, apply)

    def update_notice(self) -> str | None:
        from sn00p.updates import cached_notice

        return cached_notice()

    def proxy_label(self) -> str:
        from sn00p.config import Config

        return Config.load().proxy or "none"

    def _manifests(self):
        from sn00p.tools.manifest import load_manifests

        return load_manifests()

    def missing_tools(self, kind: str, active: bool) -> list[str]:
        from sn00p.tools.installer import is_installed, is_supported

        return sorted(
            m.name for m in self._manifests().values()
            if m.modes_for(kind, active) and is_supported(m) and not is_installed(m)
        )

    def install_tools(self, names: list[str], progress: Callable[[str], None]) -> list[str]:
        """Install the named tools; returns one result line per tool."""
        from sn00p.config import Config
        from sn00p.proxy import ProxySettings
        from sn00p.tools.installer import install

        manifests = self._manifests()
        proxy = ProxySettings(Config.load().proxy)
        lines = []
        for name in names:
            result = install(manifests[name], proxy=proxy, progress=progress)
            lines.append(f"{name}: {result.message}")
            progress(lines[-1])
        return lines

    async def run_fact(self, subject_dir: Path, fact_id: str, on_event: Callable[[ToolEvent], None]) -> None:
        from sn00p.config import Config
        from sn00p.engine import EngineOptions, run_fact
        from sn00p.proxy import ProxySettings

        config = Config.load()
        manifests = self._manifests()
        options = EngineOptions(
            active=None, only=None, skip=set(), proxy=ProxySettings(config.proxy), concurrency=config.concurrency,
        )

        def relay(event) -> None:
            status = event.status
            on_event(ToolEvent(
                event.tool, fact_id, status.state if status else "running", status.message if status else "",
                started_at=monotonic() if status is None else None,
                timeout_s=manifests[event.tool].timeout_s,
                mode=event.mode, total=event.total, new_findings=event.new_findings,
            ))

        await run_fact(subject_dir, fact_id, options, relay, stream_findings=True)

    def links(self, subject: Subject, per_fact: int) -> list[tuple[Fact, LauncherLink]]:
        from sn00p.catalogue.framework import load_framework
        from sn00p.catalogue.launcher import LinkFilters, links_for
        from sn00p.catalogue.overlay import load_overlay
        from sn00p.detect import detect

        if self._catalogue is None:
            self._catalogue = (load_framework().entries, load_overlay())
        catalogue, overlay = self._catalogue
        rows = []
        for fact in subject.facts:
            try:
                target = detect(fact.value, forced=fact.kind)
            except ValueError:
                continue
            for link in links_for(target, catalogue, overlay, LinkFilters())[:per_fact]:
                rows.append((fact, link))
        return rows

    def credits(self, subject: Subject) -> list[Credit]:
        from sn00p.report.render import credits_for

        return credits_for(subject)
