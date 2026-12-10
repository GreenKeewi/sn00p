"""Build the profile from facts the user entered and findings they confirmed."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

from sn00p.catalogue.launcher import is_web_url
from sn00p.models import Subject

PROFILE_EMPTY = "Nothing confirmed yet. Mark findings with y when they're them; they'll build the profile here."
PROFILE_SECTIONS = {
    "names": "Names", "usernames": "Usernames", "emails": "Emails", "phones": "Phones",
    "locations": "Locations", "websites": "Websites and accounts", "photos": "Photos", "dates": "Dates",
}
_FIELDS = {
    "name": "names", "username": "usernames", "usernames": "usernames", "email": "emails", "emails": "emails",
    "phone": "phones", "phones": "phones", "location": "locations", "url": "websites", "urls": "websites",
    "domain": "websites", "account": "websites", "image": "photos", "created": "dates", "joined": "dates",
}


@dataclass(frozen=True)
class ProfileSource:
    label: str
    url: str | None = None


@dataclass
class ProfileItem:
    value: str
    url: str | None = None
    sources: list[ProfileSource] = field(default_factory=list)


@dataclass
class Profile:
    sections: dict[str, list[ProfileItem]]
    to_check: dict[str, list[ProfileItem]]


def _date(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        # Some tools supply just a year or month.
        for pattern in ("%Y-%m", "%Y"):
            try:
                parsed = datetime.strptime(value, pattern)
                break
            except ValueError:
                continue
        else:
            return datetime.max.replace(tzinfo=timezone.utc)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def build_profile(subject: Subject) -> Profile:
    items: dict[str, dict[str, ProfileItem]] = {section: {} for section in PROFILE_SECTIONS}

    def add(kind: str, value: str, source: ProfileSource, site: str = "") -> None:
        section = _FIELDS.get(kind)
        value = value.strip()
        if not section or not value:
            return
        url = None
        key = " ".join(value.split()).casefold()
        if section in {"websites", "photos"}:
            url = f"https://{value}" if kind == "domain" and "://" not in value else value
            if not is_web_url(url):
                return
            key = url.rstrip("/")
            value = (site.strip() or urlsplit(url).hostname) if section == "websites" else url
        if section == "dates":
            value = f"{value.split('T', 1)[0]} · {kind}"
            key = value
        item = items[section].setdefault(key, ProfileItem(value, url))
        if source not in item.sources:
            item.sources.append(source)

    for fact in subject.facts:
        if fact.source == "user":
            add(fact.kind, fact.value, ProfileSource("you"))

    for finding in subject.findings:
        if subject.verdicts.get(finding.id) != "confirmed":
            continue
        url = finding.url if is_web_url(finding.url) else None
        host = (urlsplit(url).hostname or "").removeprefix("www.") if url else ""
        source = ProfileSource(host or f"{finding.kind} · {finding.value}", url)
        site = next(iter(finding.attributes.get("site", [])), "")
        value = url if url and _FIELDS.get(finding.kind) == "websites" else finding.value
        add(finding.kind, value, source, site)
        for kind, values in finding.attributes.items():
            for value in values:
                add(kind, value, source)

    sections = {section: list(values.values()) for section, values in items.items() if values}
    if "dates" in sections:
        sections["dates"].sort(key=lambda item: _date(item.value.split(" · ", 1)[0]))
    to_check = {section: sections[section] for section in ("names", "locations") if len(items[section]) > 1}
    return Profile(sections, to_check)
