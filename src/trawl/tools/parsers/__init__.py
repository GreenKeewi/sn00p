from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from trawl.models import Finding, Target
from trawl.tools.parsers.exiftool import parse_exiftool
from trawl.tools.parsers.holehe import parse_holehe
from trawl.tools.parsers.phoneinfoga import parse_phoneinfoga


@dataclass
class ParseContext:
    target: Target
    stdout_path: Path
    stderr_path: Path
    out_dir: Path
    exit_code: int


@dataclass
class ParseOutcome:
    findings: list[Finding]
    notes: list[str] = field(default_factory=list)


REGISTRY: dict[str, Callable[[ParseContext], list[Finding]]] = {
    "exiftool": parse_exiftool,
    "holehe": parse_holehe,
    "phoneinfoga": parse_phoneinfoga,
}


def parse(parser_id: str, ctx: ParseContext) -> ParseOutcome:
    return ParseOutcome(findings=REGISTRY[parser_id](ctx))
