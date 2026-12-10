from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from trawl.models import Finding

if TYPE_CHECKING:
    from trawl.tools.parsers import ParseContext

_HOST = re.compile(r"(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z0-9-]{2,63}")


def _sources(record: dict) -> list[str]:
    # One "source" by default; "sources" (a list) when subfinder runs with -cs.
    values = record.get("sources")
    if not isinstance(values, list):
        values = [record.get("source")]
    return list(dict.fromkeys(value.strip() for value in values if isinstance(value, str) and value.strip()))


def parse_subfinder(ctx: ParseContext) -> list[Finding]:
    try:
        text = ctx.stdout_path.read_text(encoding="utf-8-sig", errors="replace")
    except FileNotFoundError:
        return []
    domain = ctx.target.value.strip().rstrip(".").lower()
    findings: dict[str, Finding] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue  # Blank lines, stray log lines or the runner's truncation marker.
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue  # A line cut off by a timeout or the output cap.
        host = record.get("host") if isinstance(record, dict) else None
        if not isinstance(host, str):
            continue
        host = host.strip().rstrip(".").lower().removeprefix("*.")
        if not _HOST.fullmatch(host) or not (host == domain or host.endswith(f".{domain}")):
            continue
        sources = _sources(record)
        if host in findings:
            known = findings[host].attributes.setdefault("sources", [])
            known.extend(source for source in sources if source not in known)
            continue
        findings[host] = Finding(
            kind="subdomain", value=host, url=f"https://{host}", confidence=1.0, sources=["subfinder"],
            raw_ref=str(ctx.stdout_path), attributes={"sources": sources} if sources else {},
        )
    return list(findings.values())
