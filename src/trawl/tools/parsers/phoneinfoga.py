from __future__ import annotations

import re
from typing import TYPE_CHECKING

from trawl.models import Finding, finding_id

if TYPE_CHECKING:
    from trawl.tools.parsers import ParseContext

# PhoneInfoga v2.11.0 lib/output/console.go prints one "Results for <scanner>" block per scanner
# that returned data, with "Key: value" lines built from each result struct's `console` tags.
# Nested slices are indented with tabs. An optional "The following scanners returned errors:"
# block and an "N scanner(s) succeeded" line come last.
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_RESULTS = re.compile(r"^Results for (\w+)$")
_ERRORS = "The following scanners returned errors:"
_SUMMARY = re.compile(r"^\d+ scanner\(s\) succeeded$")
_E164 = re.compile(r"\+[1-9]\d{5,14}")

# Scanner field -> attribute. local: lib/remote/local_scanner.go; numverify: numverify_scanner.go;
# ovh: ovh_scanner.go.
_FIELDS = {
    ("local", "E164"): "phones",
    ("local", "Local"): "phones",
    ("local", "Country"): "location",
    ("local", "Carrier"): "carrier",
    ("numverify", "International format"): "phones",
    ("numverify", "Local format"): "phones",
    ("numverify", "Country name"): "location",
    ("numverify", "Location"): "location",
    ("numverify", "Carrier"): "carrier",
    ("numverify", "Line type"): "line_type",
    ("ovh", "City"): "location",
}


def _link(kind: str, url: str, ctx: ParseContext, attributes: dict[str, list[str]]) -> Finding:
    return Finding(
        kind=kind,
        value=url,
        url=url,
        confidence=1.0,
        sources=["phoneinfoga"],
        raw_ref=str(ctx.stdout_path),
        id=finding_id(kind, url),
        attributes=attributes,
    )


def parse_phoneinfoga(ctx: ParseContext) -> list[Finding]:
    try:
        text = ctx.stdout_path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []

    attributes: dict[str, list[str]] = {}
    links: list[Finding] = []
    scanner: str | None = None
    category: str | None = None
    title: str | None = None
    for raw_line in _ANSI.sub("", text).splitlines():
        line = raw_line.rstrip("\r")
        stripped = line.strip()
        if match := _RESULTS.match(stripped):
            scanner, category, title = match.group(1), None, None
            continue
        if stripped == _ERRORS or _SUMMARY.match(stripped):
            scanner = None
            continue
        if scanner is None or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        key, value = key.strip(), value.strip()

        if scanner == "googlesearch":
            # Category lines ("Social media:") then tab-indented "URL: <google dork>" lines.
            # The scanner only builds these URLs; it sends no request.
            if not value and not line.startswith("\t"):
                category = key
            elif key == "URL" and value.startswith("https://"):
                links.append(_link("search_link", value, ctx, {"category": [category]} if category else {}))
        elif scanner == "googlecse":
            # Items: "\tTitle: ..." then "\tURL: ..." for each Custom Search hit (needs API keys).
            if key == "Title" and line.startswith("\t"):
                title = value or None
            elif key == "URL" and line.startswith("\t") and value.startswith(("https://", "http://")):
                links.append(_link("search_result", value, ctx, {"title": [title]} if title else {}))
                title = None
        elif value and (name := _FIELDS.get((scanner, key))):
            attributes.setdefault(name, []).append(value)

    findings = []
    if "phones" in attributes:
        # E.164 first ("+14155552671"), then the display formats.
        attributes["phones"].sort(key=lambda phone: _E164.fullmatch(phone) is None)
    e164 = next((phone for phone in attributes.get("phones", []) if _E164.fullmatch(phone)), None)
    if attributes:
        number = e164 or ctx.target.value
        findings.append(Finding(
            kind="phone_info",
            value=number,
            url=None,
            confidence=1.0,
            sources=["phoneinfoga"],
            raw_ref=str(ctx.stdout_path),
            id=finding_id("phone_info", number),
            attributes={key: list(dict.fromkeys(values)) for key, values in attributes.items()},
        ))
    unique: dict[str, Finding] = {}
    for link in links:
        unique.setdefault(link.id, link)
    return [*findings, *unique.values()]
