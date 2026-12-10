import asyncio
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from filelock import FileLock

from sn00p.detect import detect
from sn00p.findings import merge_findings
from sn00p.models import Fact, RunRecord, Subject, Target, ToolStatus, Verdict
from sn00p.proxy import ProxySettings
from sn00p.report.render import write_subject_report
from sn00p.scoring import _normalized_value
from sn00p.store import locked_subject, update_subject
from sn00p.tools.manifest import ToolManifest, load_manifests
from sn00p.tools.runner import RunEvent, RunHandle, RunOptions, plan_run, run_tools

_REPORT_FORMATS = {"html", "json", "md"}
ACTIVE_WARNING = "Active mode: some checks contact the target directly, and the target may notice."


@dataclass(frozen=True)
class EngineOptions:
    active: bool | None
    only: set[str] | None
    skip: set[str]
    proxy: ProxySettings
    concurrency: int


def _update_and_report(
    subject_dir: Path, change: Callable[[Subject], None], formats: set[str] | None = None,
) -> Subject:
    def commit(subject: Subject) -> None:
        change(subject)
        # Generate reports while holding the same lock as the subject update.
        # Otherwise an older in-memory subject could overwrite newer reports.
        existing = {fmt for fmt in _REPORT_FORMATS if (subject_dir / f"report.{fmt}").is_file()}
        write_subject_report(subject, subject_dir, existing | (formats if formats is not None else existing or _REPORT_FORMATS))

    return update_subject(subject_dir, commit)


def _fact_key(kind: str, value: str) -> str:
    # Registrable-domain matching is useful for scoring, but two subdomains are
    # distinct inputs for the tool runner.
    if kind == "domain":
        return value.casefold().rstrip(".")
    return _normalized_value(kind, value) or (value if kind == "file" else value.casefold())


def _add_fact(
    subject_dir: Path, kind: str, value: str, region: str | None = None, *, formats: set[str] | None = None,
) -> Fact:
    target = detect(value, forced=kind, region=region)
    if not target.value:
        raise ValueError("target must not be empty")
    key = _fact_key(target.kind, target.value)
    fact = Fact(uuid4().hex[:8], target.kind, target.value, "user", None, datetime.now(timezone.utc))

    def append(subject: Subject) -> None:
        nonlocal fact
        for existing in subject.facts:
            if existing.kind == target.kind and _fact_key(existing.kind, existing.value) == key:
                fact = existing
                return
        subject.facts.append(fact)

    _update_and_report(subject_dir, append, formats)
    return fact


def add_fact(subject_dir: Path, kind: str, value: str, region: str | None = None) -> Fact:
    return _add_fact(subject_dir, kind, value, region)


def remove_fact(subject_dir: Path, fact_id: str, *, missing_ok: bool = True) -> None:
    def remove(subject: Subject) -> None:
        if not missing_ok and not any(fact.id == fact_id for fact in subject.facts):
            raise ValueError(f"Unknown fact {fact_id!r}. Use sn00p subject show to find the ID.")
        subject.facts = [fact for fact in subject.facts if fact.id != fact_id]
        for finding in subject.findings:
            finding.seed_facts = [seed for seed in finding.seed_facts if seed != fact_id]

    _update_and_report(subject_dir, remove)


def set_verdict(subject_dir: Path, finding_id: str, verdict: Verdict) -> None:
    if verdict not in {"unreviewed", "confirmed", "rejected"}:
        raise ValueError(f"unknown verdict {verdict!r}")

    def save(subject: Subject) -> None:
        if not any(finding.id == finding_id for finding in subject.findings):
            raise ValueError(f"unknown finding {finding_id!r}")
        subject.verdicts[finding_id] = verdict

    _update_and_report(subject_dir, save)


def rewrite_reports(subject_dir: Path) -> dict[str, Path]:
    with locked_subject(subject_dir) as subject:
        return write_subject_report(subject, subject_dir, _REPORT_FORMATS)


async def run_fact(
    subject_dir: Path, fact_id: str, opts: EngineOptions, on_event: Callable[[RunEvent], None],
    *, stream_findings: bool = False,
) -> RunRecord:
    return await _run_fact(subject_dir, fact_id, opts, on_event, stream_findings=stream_findings)


async def _run_fact(
    subject_dir: Path, fact_id: str, opts: EngineOptions, on_event: Callable[[RunEvent], None],
    *, formats: set[str] | None = None,
    install_missing: Callable[[list[ToolManifest]], bool] | None = None,
    stream_findings: bool = False,
) -> RunRecord:
    subject_dir = subject_dir.resolve()
    started = datetime.now(timezone.utc)
    run_id = f"{started:%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
    out_dir = Path("runs") / run_id
    raw_dir = out_dir / "raw"
    with ExitStack() as run:
        with locked_subject(subject_dir) as subject:
            # Active modes (they contact the target directly) run only when the user turned them on:
            # `--active` for one CLI run, or the subject's Active toggle (confirmed in the TUI).
            active = subject.active if opts.active is None else opts.active
            fact = next((fact for fact in subject.facts if fact.id == fact_id), None)
            if fact is None:
                raise ValueError(f"unknown fact {fact_id!r}")
            if opts.concurrency < 1:
                raise ValueError("concurrency must be positive")

            # Keep deletion out while tools can create raw files, including between saves.
            run.enter_context(FileLock(subject_dir / f".run-{run_id}.lock"))
            (subject_dir / raw_dir).mkdir(parents=True)
        run_options = RunOptions(active, opts.only, opts.skip, opts.proxy, opts.concurrency, subject_dir / out_dir)
        target = Target(fact.kind, fact.value, fact.value)
        manifests = load_manifests()
        planned, statuses = plan_run(target, manifests, run_options)
        if install_missing is not None:
            missing = dict.fromkeys(status.tool for status in statuses if status.message.startswith("not installed:"))
            if missing and install_missing([manifests[name] for name in missing]):
                planned, statuses = plan_run(target, manifests, run_options)

        handle = RunHandle([], statuses)
        record = RunRecord(run_id, fact_id, started, None, statuses, opts.proxy.url is not None, False, raw_dir.as_posix())
        total = len(planned) + len(statuses)
        saved = 0

        def persist_findings(current: Subject) -> None:
            # A concurrent removal must not put the removed fact back into the evidence.
            seeds = [fact_id] if any(item.id == fact_id for item in current.facts) else []
            by_id = {finding.id: finding for finding in current.findings}
            for finding in handle.findings[saved:]:
                existing = by_id.get(finding.id)
                incoming = replace(finding, seed_facts=seeds)
                if existing is not None:
                    incoming = replace(incoming, kind=existing.kind, value=existing.value)
                    incoming, = merge_findings([existing, incoming])
                by_id[finding.id] = incoming
            current.findings = list(by_id.values())

        def persist(current: Subject) -> None:
            if saved < len(handle.findings):
                persist_findings(current)
            current.runs.append(record)

        def relay(event: RunEvent) -> None:
            nonlocal saved
            added = None
            if event.phase == "done":
                added = 0
                if saved < len(handle.findings):
                    def save(current: Subject) -> None:
                        nonlocal added
                        before = len(current.findings)
                        persist_findings(current)
                        added = len(current.findings) - before

                    _update_and_report(subject_dir, save, formats)
                    saved = len(handle.findings)
            on_event(replace(event, total=total, new_findings=added))

        try:
            emit = relay if stream_findings else on_event
            for status in statuses:
                emit(RunEvent(status.tool, "done", status))
            await run_tools(planned, run_options, handle, emit)
        except (asyncio.CancelledError, KeyboardInterrupt):
            record.interrupted = True
            raise
        finally:
            record.finished_at = datetime.now(timezone.utc)
            _update_and_report(subject_dir, persist, formats)
        return record
