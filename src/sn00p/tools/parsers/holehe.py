from __future__ import annotations

import ast
import csv
import re
from typing import TYPE_CHECKING

from sn00p.models import Finding, finding_id

if TYPE_CHECKING:
    from pathlib import Path

    from sn00p.tools.parsers import ParseContext

# Holehe 1.61 core.export_csv(): holehe_<round(timestamp)>_<email>_results.csv in the CWD.
_CSV_GLOB = "holehe_*_results.csv"
# core.print_result(): "[+] <domain>[ <recovery email>][ / <phone>][ / FullName ...]".
_USED_LINE = re.compile(r"^\[\+\] ([A-Za-z0-9.-]+\.[A-Za-z]{2,})(?:\s|$)")
_DOMAIN = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$")


_MASKS = ("*", "\u2022", "\u2026")


def _split(value: str | None) -> tuple[list[str], list[str]]:
    # mail_ru joins several values with ", ". Recovery values are usually masked ("t***@gmail.com").
    # Masked values go under masked_* keys: they are hints to read, not identifiers that could
    # become leads or match evidence.
    parts = [part.strip() for part in (value or "").split(",") if part.strip()]
    masked = [part for part in parts if any(mark in part for mark in _MASKS)]
    return [part for part in parts if part not in masked], masked


def _others(value: str | None) -> dict:
    # The CSV stores the module's "others" dict as its Python repr.
    if not value:
        return {}
    try:
        others = ast.literal_eval(value)
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return {}
    return others if isinstance(others, dict) else {}


def _attributes(row: dict[str, str | None]) -> dict[str, list[str]]:
    emails, masked_emails = _split(row.get("emailrecovery"))
    phones, masked_phones = _split(row.get("phoneNumber"))
    attributes: dict[str, list[str]] = {
        "emails": emails,
        "masked_emails": masked_emails,
        "phones": phones,
        "masked_phones": masked_phones,
        "name": [],
        "urls": [],
        "created": [],
    }
    others = _others(row.get("others"))
    full_name = others.get("FullName")
    if isinstance(full_name, str):
        # gravatar: "<display name> / <profile URL>"; odnoklassniki: masked "<name>; <info>; <registered>".
        for part in (piece.strip() for piece in full_name.split(" / ")):
            if part.startswith(("http://", "https://")):
                attributes["urls"].append(part)
            elif part:
                attributes["name"].append(part)
    created = others.get("Date, time of the creation")
    if isinstance(created, str) and created.strip():
        attributes["created"].append(created.strip())
    return {key: list(dict.fromkeys(values)) for key, values in attributes.items() if values}


def _finding(domain: str, raw: Path, attributes: dict[str, list[str]]) -> Finding | None:
    domain = domain.strip().lower().rstrip(".")
    if not _DOMAIN.match(domain):
        return None
    url = f"https://{domain}"
    return Finding(
        kind="account",
        value=url,
        url=url,
        confidence=1.0,
        sources=["holehe"],
        raw_ref=str(raw),
        id=finding_id("account", url),
        attributes=attributes,
    )


def _from_csv(path: Path) -> list[Finding] | None:
    try:
        with path.open(encoding="utf-8-sig", errors="replace", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except csv.Error:
        return None
    findings = []
    for row in rows:
        if (row.get("exists") or "").strip() != "True" or (row.get("rateLimit") or "").strip() == "True":
            continue
        finding = _finding(row.get("domain") or "", path, _attributes(row))
        if finding:
            findings.append(finding)
    return findings


def _from_stdout(ctx: ParseContext) -> list[Finding]:
    # Fallback for issue #330: the CSV export can crash after the results were printed.
    try:
        text = ctx.stdout_path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []
    findings = []
    for line in text.splitlines():
        match = _USED_LINE.match(line.strip())
        if match:
            finding = _finding(match.group(1), ctx.stdout_path, {})
            if finding:
                findings.append(finding)
    return findings


def parse_holehe(ctx: ParseContext) -> list[Finding]:
    exports = sorted(ctx.out_dir.glob(_CSV_GLOB))
    findings = _from_csv(exports[-1]) if exports else None
    if findings is None:
        findings = _from_stdout(ctx)
    unique: dict[str, Finding] = {}
    for finding in findings:
        unique.setdefault(finding.id, finding)
    return list(unique.values())
