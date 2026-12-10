from dataclasses import dataclass
from datetime import datetime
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


@dataclass(slots=True)
class Finding:
    kind: str
    value: str
    url: str | None
    confidence: float
    sources: list[str]
    raw_ref: str | None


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
class RunResult:
    target: Target
    started_at: datetime
    finished_at: datetime | None
    findings: list[Finding]
    statuses: list[ToolStatus]
    links: list[LauncherLink]
    suggestions: list[Target]
    credits: list[Credit]
    proxy_used: bool
    interrupted: bool
