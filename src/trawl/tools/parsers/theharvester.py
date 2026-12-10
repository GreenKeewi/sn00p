from __future__ import annotations

import ipaddress
import json
import re
from typing import TYPE_CHECKING

from trawl.models import Finding

if TYPE_CHECKING:
    from trawl.tools.parsers import ParseContext

# theHarvester writes <name>.json for `-f <name>`; the manifest passes `-f theharvester`.
OUTPUT_FILE = "theharvester.json"
SOURCE = "theHarvester"
_HOST = re.compile(r"(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z0-9-]{2,63}")
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def _strings(data: dict, key: str) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list):
        raise ValueError(f"expected a list for {key!r}")
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _ip(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        pass
    try:
        return str(ipaddress.ip_network(value, strict=False))
    except ValueError:
        return None


def _finding(kind: str, value: str, url: str | None, raw_ref: str, attributes: dict | None = None) -> Finding:
    return Finding(kind=kind, value=value, url=url, confidence=1.0, sources=[SOURCE], raw_ref=raw_ref,
                   attributes=attributes or {})


def parse_theharvester(ctx: ParseContext) -> list[Finding]:
    path = ctx.out_dir / OUTPUT_FILE
    try:
        text = path.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return []
    if not text:
        return []
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("expected a theHarvester JSON object")
    raw_ref = str(path)
    domain = ctx.target.value.strip().rstrip(".").lower()

    emails = dict.fromkeys(
        email.lower() for email in _strings(data, "emails") if _EMAIL.fullmatch(email)
    )

    # Hosts are "name" or, after DNS resolution, "name:ip1,ip2".
    hosts: dict[str, list[str]] = {}
    for entry in _strings(data, "hosts"):
        name, _, addresses = entry.partition(":")
        name = name.strip().rstrip(".").lower().removeprefix("*.")
        if name == domain or not name.endswith(f".{domain}") or not _HOST.fullmatch(name):
            continue
        ips = hosts.setdefault(name, [])
        for address in addresses.split(","):
            if (ip := _ip(address.strip())) and ip not in ips:
                ips.append(ip)

    ips = dict.fromkeys(ip for value in _strings(data, "ips") if (ip := _ip(value)))

    findings = [_finding("email", email, None, raw_ref) for email in emails]
    findings += [
        _finding("subdomain", host, f"https://{host}", raw_ref, {"ips": addresses} if addresses else None)
        for host, addresses in hosts.items()
    ]
    findings += [_finding("ip", ip, None, raw_ref) for ip in ips]
    return findings
