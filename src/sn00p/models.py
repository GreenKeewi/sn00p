from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha1
from typing import Literal


@dataclass(slots=True)
class Target:
    kind: str
    value: str
    raw: str
    guessed: bool = False
    hint: str | None = None


@dataclass(slots=True)
class LauncherLink:
    name: str
    url: str
    filled: bool
    paste_hint: str | None
    category_path: tuple[str, ...]
    pricing: str | None
    registration: bool | None
    opsec: str | None
    status: str | None
    source: Literal["framework", "overlay"]
    description: str | None


def _normalized(kind: str, value: str) -> str:
    if kind in {"email", "domain", "username"}:
        return value.lower()
    if kind in {"url", "account"}:
        return value.rstrip("/")
    return value


def finding_id(kind: str, value: str) -> str:
    return sha1((kind + _normalized(kind, value)).encode("utf-8")).hexdigest()[:12]


@dataclass(slots=True)
class Finding:
    kind: str
    value: str
    url: str | None
    confidence: float
    sources: list[str]
    raw_ref: str | None
    id: str = ""
    attributes: dict[str, list[str]] = field(default_factory=dict)
    seed_facts: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.id:
            self.id = finding_id(self.kind, self.value)


@dataclass(slots=True)
class ToolStatus:
    tool: str
    state: Literal["ok", "partial", "failed", "timeout", "skipped", "unavailable", "interrupted"]
    message: str
    duration_s: float


@dataclass(slots=True)
class Credit:
    name: str
    author: str
    license: str
    url: str
    kind: Literal["tool", "site", "catalogue"]


@dataclass(slots=True)
class Fact:
    id: str
    kind: str
    value: str
    source: Literal["user", "lead"]
    from_finding: str | None
    added_at: datetime


@dataclass(slots=True)
class RunRecord:
    id: str
    fact_id: str
    started_at: datetime
    finished_at: datetime | None
    statuses: list[ToolStatus]
    proxy_used: bool
    interrupted: bool
    raw_dir: str


Verdict = Literal["unreviewed", "confirmed", "rejected"]


@dataclass(slots=True)
class Subject:
    id: str
    label: str
    created_at: datetime
    facts: list[Fact]
    findings: list[Finding]
    verdicts: dict[str, Verdict]
    runs: list[RunRecord]
    active: bool = False
    schema_version: int = 1

    def deletion_prompt(self) -> str:
        def count(n: int, word: str) -> str:
            return f"{n} {word}" if n == 1 else f"{n} {word}s"

        return (
            f'Delete "{self.label}"? It has {count(len(self.facts), "fact")}, '
            f'{count(len(self.findings), "finding")} and {count(len(self.runs), "run")}. It goes to the trash.'
        )
