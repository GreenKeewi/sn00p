from dataclasses import dataclass
from urllib.parse import quote, urlsplit

from trawl.catalogue.category_map import types_for_path
from trawl.catalogue.framework import FrameworkEntry
from trawl.catalogue.overlay import OverlayEntry
from trawl.models import LauncherLink, Target


@dataclass
class LinkFilters:
    free_only: bool = False
    no_signup: bool = False
    passive_only: bool = False
    include_dead: bool = False


def _allowed(entry: FrameworkEntry, filters: LinkFilters) -> bool:
    if not filters.include_dead and (entry.status in {"down", "defunct"} or entry.deprecated):
        return False
    if filters.free_only and entry.pricing != "free":
        return False
    if filters.no_signup and entry.registration is not False:
        return False
    return not filters.passive_only or entry.opsec == "passive"


def is_web_url(url: str | None) -> bool:
    if not url:
        return False
    if any(char.isspace() or ord(char) < 32 or char in '<>"\\\x7f' for char in url):
        return False
    try:
        parts = urlsplit(url)
        return parts.scheme in {"http", "https"} and bool(parts.hostname)
    except ValueError:
        return False


def links_for(
    target: Target,
    catalogue: list[FrameworkEntry],
    overlay: list[OverlayEntry],
    filters: LinkFilters,
) -> list[LauncherLink]:
    by_url = {entry.match_url: entry for entry in overlay if entry.match_url}
    by_name = {entry.match_name: entry for entry in overlay if entry.match_name}
    entries = [(entry, by_url.get(entry.url) or by_name.get(entry.name), "framework") for entry in catalogue]
    entries.extend((entry.extra, entry, "overlay") for entry in overlay if entry.extra is not None)

    host = None
    if target.kind == "url":
        try:
            host = urlsplit(target.value).hostname
        except ValueError:
            pass

    links = []
    for entry, rule, source in entries:
        kinds = types_for_path(entry.category_path)
        if not _allowed(entry, filters) or (target.kind not in kinds and not (host and "domain" in kinds)):
            continue
        templates = rule.query_template if rule else {}
        kind, value = target.kind, target.value
        if host and "domain" in kinds and (kind not in kinds or kind not in templates):
            kind, value = "domain", host
        template = templates.get(kind)
        if kind == "crypto" and (entry.input or "").startswith("Ethereum address") and not value.startswith("0x"):
            template = None
        url = template.replace("{value}", quote(value, safe="")) if template else entry.url
        filled = bool(template and "{value}" in template and is_web_url(url))
        if not filled:
            url = entry.url
            if not is_web_url(url):
                continue
        links.append(LauncherLink(
            name=entry.name,
            url=url,
            filled=filled,
            paste_hint=None if filled else f"Paste {kind}: {value}",
            category_path=entry.category_path,
            pricing=entry.pricing,
            registration=entry.registration,
            opsec=entry.opsec,
            status=entry.status,
            source=source,
            description=entry.description,
        ))
    return sorted(links, key=lambda link: (
        not link.filled, link.status != "live", link.pricing != "free", link.name.casefold()
    ))
