from __future__ import annotations

import ast
import json
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from trawl.models import Finding, finding_id

if TYPE_CHECKING:
    from trawl.tools.parsers import ParseContext

# Maigret 0.6.7 with `-J ndjson -fo .` writes `report_<username>_ndjson.json` into its
# working directory (trawl's isolated raw dir) when the scan ends: one JSON object per
# claimed site. `status.ids` holds the profile fields extracted by socid_extractor, all
# as strings (lists are Python reprs, e.g. "['https://a', 'https://b']");
# `ids_usernames` maps the plausible usernames it found to their id type, and
# `ids_links` lists the profile's links.
_FIELDS = {
    "name": ("fullname", "full_name", "name"),
    "location": ("location", "country", "city"),
    "bio": ("bio", "about"),
    "emails": ("email", "emails"),
    "created": ("created_at",),
    "image": ("image", "avatar"),
}
_SIMILAR_CONFIDENCE = 0.25  # a site searched by similarity, not an exact profile URL


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("[") and text.endswith("]"):
            try:
                value = ast.literal_eval(text)
            except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                return [text]
        else:
            return [text] if text and text not in ("None", "null") else []
    if isinstance(value, (list, tuple)):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return []


def _web_url(value: object) -> str | None:
    url = value.strip() if isinstance(value, str) else ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    return url if parts.scheme in ("http", "https") and parts.hostname else None


def _attributes(record: dict, status: dict, searched: str) -> dict[str, list[str]]:
    ids = status.get("ids")
    ids = ids if isinstance(ids, dict) else {}
    attributes: dict[str, list[str]] = {}
    site = record.get("sitename") or status.get("site_name")
    if isinstance(site, str) and site.strip():
        attributes["site"] = [site.strip()]
    for attribute, keys in _FIELDS.items():
        attributes[attribute] = [value for key in keys for value in _strings(ids.get(key))]
    attributes["emails"] = [email for email in attributes["emails"] if "@" in email]

    links = _strings(record.get("ids_links")) + _strings(ids.get("links")) + _strings(ids.get("website"))
    attributes["urls"] = links

    usernames = record.get("ids_usernames")
    found = usernames.items() if isinstance(usernames, dict) else []
    attributes["usernames"] = [
        name.strip() for name, id_type in found
        if id_type == "username" and isinstance(name, str) and name.strip()
        and name.strip().casefold() != searched.casefold()
    ]
    return {key: list(dict.fromkeys(values)) for key, values in attributes.items() if values}


def parse_maigret(ctx: ParseContext) -> list[Finding]:
    findings: dict[str, Finding] = {}
    for path in sorted(ctx.out_dir.glob("report_*_ndjson.json")):
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        records, bad = 0, 0
        for line in lines:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                bad += 1
                continue
            if not isinstance(record, dict) or not isinstance(record.get("status"), dict):
                bad += 1
                continue
            records += 1
            status = record["status"]
            if status.get("status") != "Claimed":
                continue
            url = _web_url(status.get("url")) or _web_url(record.get("url_user"))
            if url is None:
                continue
            searched = status.get("username") or record.get("username") or ctx.target.value
            finding = Finding(
                kind="account",
                value=url,
                url=url,
                confidence=_SIMILAR_CONFIDENCE if record.get("is_similar") is True else 0.5,
                sources=["maigret"],
                raw_ref=str(path),
                id=finding_id("account", url),
                attributes=_attributes(record, status, str(searched)),
            )
            findings.setdefault(finding.id, finding)
        if bad and not records:
            raise ValueError(f"{path.name}: not a Maigret ndjson report")
    return list(findings.values())
