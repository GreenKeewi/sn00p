import json
import re
import shutil
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, replace, dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from filelock import FileLock, Timeout
from send2trash import send2trash

from sn00p import __version__
from sn00p.config import Config
from sn00p.leads import Lead, _lead_target
from sn00p.models import Fact, Finding, RunRecord, Subject, ToolStatus
from sn00p.paths import _WINDOWS_RESERVED, atomic_write, default_cases_dir
from sn00p.scoring import _normalized_value

SUBJECT_FILE = "subject.json"
_SCHEMA_VERSION = 1


class SubjectSchemaError(ValueError):
    pass


class TrashUnavailableError(OSError):
    pass


@dataclass(slots=True)
class SubjectSummary:
    dir: Path
    label: str
    fact_count: int
    finding_count: int
    updated_at: datetime


def _slug(label: str) -> str:
    folded = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9._]+", "-", folded.lower()).strip(".-")[:40].rstrip(".-") or "target"
    stem, separator, extension = slug.partition(".")
    if stem in _WINDOWS_RESERVED:
        slug = f"{stem}-t{separator}{extension}"[:40].rstrip(".-")
    return slug


def _finding_dict(finding) -> dict:
    # Same shape as asdict(finding), without asdict's deep-copy cost (subjects can hold 35k+ findings).
    return {
        "kind": finding.kind, "value": finding.value, "url": finding.url, "confidence": finding.confidence,
        "sources": list(finding.sources), "raw_ref": finding.raw_ref, "id": finding.id,
        "attributes": {key: list(values) for key, values in finding.attributes.items()},
        "seed_facts": list(finding.seed_facts),
    }


def _save_subject(subject: Subject, path: Path) -> None:
    data = asdict(replace(subject, findings=[]))
    data["findings"] = [_finding_dict(finding) for finding in subject.findings]
    data["sn00p_version"] = __version__
    big = len(subject.findings) > 2000
    content = json.dumps(data, default=datetime.isoformat, ensure_ascii=False, indent=None if big else 2)
    atomic_write(path, (content + "\n").encode("utf-8"))


def create_subject(label: str, cases_dir: Path) -> tuple[Subject, Path]:
    cases_dir.mkdir(parents=True, exist_ok=True)
    slug = _slug(label)
    directory = cases_dir / slug
    number = 2
    while True:
        with _subject_guard(cases_dir.resolve() / directory.name):
            try:
                directory.mkdir()
            except FileExistsError:
                suffix = f"-{number}"
                directory = cases_dir / (slug[:40 - len(suffix)].rstrip(".-") + suffix)
                number += 1
            else:
                subject = Subject(uuid4().hex[:8], label, datetime.now(timezone.utc), [], [], {}, [])
                _save_subject(subject, directory / SUBJECT_FILE)
                return subject, directory


def _read_subject(path: Path) -> Subject:
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError(f"Invalid subject file {path}")
    schema = data.get("schema_version", "unknown")
    if type(schema) is not int or schema != _SCHEMA_VERSION:
        version = data.get("sn00p_version", "unknown version")
        raise SubjectSchemaError(f"Subject was made by sn00p {version}, schema {schema}. "
                                 f"This version supports schema {_SCHEMA_VERSION}.")
    data.pop("sn00p_version", None)
    data.pop("trawl_version", None)  # files saved before the rename
    data["created_at"] = datetime.fromisoformat(data["created_at"])
    data["facts"] = [Fact(**{**fact, "added_at": datetime.fromisoformat(fact["added_at"])})
                     for fact in data["facts"]]
    data["findings"] = [Finding(**finding) for finding in data["findings"]]
    for run in data["runs"]:
        run["started_at"] = datetime.fromisoformat(run["started_at"])
        if run["finished_at"] is not None:
            run["finished_at"] = datetime.fromisoformat(run["finished_at"])
        run["statuses"] = [ToolStatus(**status) for status in run["statuses"]]
    data["runs"] = [RunRecord(**run) for run in data["runs"]]
    return Subject(**data)


@contextmanager
def _subject_guard(folder: Path, timeout: float = -1) -> Iterator[None]:
    # Windows cannot move the folder with its original .lock handle open.
    # Keep a lock beside the folder so writers stay blocked during the move.
    with FileLock(folder.parent / f".{folder.name}.lock", timeout=timeout):
        yield


@contextmanager
def locked_subject(dir: Path) -> Iterator[Subject]:
    folder = dir.resolve()
    path = folder / SUBJECT_FILE
    if not path.is_file():
        raise FileNotFoundError(f"No subject at {dir}. Use sn00p subject list to find it.")
    with _subject_guard(folder):
        if not path.is_file():
            raise FileNotFoundError(f"No subject at {dir}. Use sn00p subject list to find it.")
        # On Windows an open subject.json can prevent replacement by another process.
        with FileLock(folder / ".lock"):
            yield _read_subject(path)


@contextmanager
def _deletion_guard(folder: Path, cases_dir: Path | None) -> Iterator[Path]:
    directory = folder.resolve()
    cases = (cases_dir or Config.load().cases_dir or default_cases_dir()).resolve()
    if cases not in directory.parents:
        raise ValueError("Choose a subject folder inside the cases folder.")
    path = directory / SUBJECT_FILE
    if not path.is_file() or path.is_symlink():
        raise FileNotFoundError(f"No subject at {folder}. Use sn00p subject list to find it.")
    try:
        with _subject_guard(directory, timeout=0):
            if not path.is_file() or path.is_symlink():
                raise FileNotFoundError(f"No subject at {folder}. Use sn00p subject list to find it.")
            with FileLock(directory / ".lock", timeout=0):
                for run_lock in directory.glob(".run-*.lock"):
                    with FileLock(run_lock, timeout=0):
                        pass
            yield directory
    except Timeout as error:
        raise OSError("This subject is open in another sn00p window. Close it first.") from error


def subject_for_deletion(folder: Path, *, cases_dir: Path | None = None) -> Subject:
    with _deletion_guard(folder, cases_dir) as directory:
        return _read_subject(directory / SUBJECT_FILE)


def delete_subject(
    folder: Path, *, permanent: bool = False, cases_dir: Path | None = None, expected_id: str | None = None,
) -> str:
    with _deletion_guard(folder, cases_dir) as directory:
        if expected_id is not None and _read_subject(directory / SUBJECT_FILE).id != expected_id:
            raise ValueError("This subject changed. Select it again.")
        try:
            send2trash(directory)
        except Exception as error:
            if not permanent:
                raise TrashUnavailableError("Could not move this subject to the trash.") from error
            shutil.rmtree(directory)
            return "deleted"
        return "trash"


def load_subject(dir: Path) -> Subject:
    with locked_subject(dir) as subject:
        return subject


def update_subject(dir: Path, fn: Callable[[Subject], None]) -> Subject:
    dir = dir.resolve()
    with locked_subject(dir) as subject:
        fn(subject)
        _save_subject(subject, dir / SUBJECT_FILE)
    return subject


def list_subjects(cases_dir: Path) -> list[SubjectSummary]:
    try:
        directories = list(cases_dir.iterdir())
    except OSError:
        return []

    summaries = []
    for directory in directories:
        try:
            subject = load_subject(directory)
            mtime = (directory / SUBJECT_FILE).stat().st_mtime
            summaries.append(SubjectSummary(directory, subject.label, len(subject.facts),
                                            len(subject.findings), datetime.fromtimestamp(mtime, timezone.utc)))
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            continue
    return sorted(summaries, key=lambda summary: (-summary.updated_at.timestamp(), summary.dir.name))


def add_lead(subject_dir: Path, lead: Lead) -> Fact:
    validated = _lead_target(lead.kind, lead.value)
    if validated is None:
        raise ValueError(f"Invalid {lead.kind} lead")
    target, normalized = validated
    fact = Fact(uuid4().hex[:8], target.kind, target.value, "lead", lead.from_finding, datetime.now(timezone.utc))

    def append(subject: Subject) -> None:
        nonlocal fact
        if subject.verdicts.get(lead.from_finding) == "rejected":
            raise ValueError("The finding that produced this lead was rejected")
        for existing in subject.facts:
            if existing.kind == lead.kind and _normalized_value(existing.kind, existing.value) == normalized:
                fact = existing
                return
        subject.facts.append(fact)

    update_subject(subject_dir, append)
    return fact
