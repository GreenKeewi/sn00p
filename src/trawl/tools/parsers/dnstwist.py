from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from trawl.models import Finding

if TYPE_CHECKING:
    from trawl.tools.parsers import ParseContext

_DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})")
# dnstwist JSON field -> trawl attribute name. Text fields become one-item lists.
_FIELDS = {
    "fuzzer": "fuzzer",
    "dns_a": "ips",
    "dns_aaaa": "ips",
    "dns_mx": "mx",
    "dns_ns": "ns",
    "whois_created": "created",
    "whois_registrar": "registrar",
    "banner_http": "banner_http",
    "banner_smtp": "banner_smtp",
}


def _values(value: object) -> list[str]:
    items = value if isinstance(value, list) else [value]
    # dnstwist marks failed lookups with "!ServFail" and similar; those are not data.
    return [item.strip() for item in items if isinstance(item, str) and item.strip() and not item.startswith("!")]


def parse_dnstwist(ctx: ParseContext) -> list[Finding]:
    try:
        text = ctx.stdout_path.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return []
    if not text:
        return []  # dnstwist prints nothing, not even [], when no domain matched.
    records = json.loads(text)
    if not isinstance(records, list):
        raise ValueError("expected a dnstwist JSON array")
    original = ctx.target.value.strip().rstrip(".").lower()
    findings: dict[str, Finding] = {}
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("domain"), str):
            continue
        domain = record["domain"].strip().rstrip(".").lower()
        if record.get("fuzzer") == "*original" or domain == original or not _DOMAIN.fullmatch(domain):
            continue
        attributes: dict[str, list[str]] = {}
        for field, name in _FIELDS.items():
            for value in _values(record.get(field)):
                bucket = attributes.setdefault(name, [])
                if value not in bucket:
                    bucket.append(value)
        if domain in findings:
            known = findings[domain].attributes
            for name, values in attributes.items():
                bucket = known.setdefault(name, [])
                bucket.extend(value for value in values if value not in bucket)
            continue
        findings[domain] = Finding(
            kind="lookalike_domain", value=domain, url=f"https://{domain}", confidence=1.0, sources=["dnstwist"],
            raw_ref=str(ctx.stdout_path), attributes=attributes,
        )
    return list(findings.values())
