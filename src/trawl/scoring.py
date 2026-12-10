import unicodedata
from dataclasses import dataclass
from typing import Literal
from urllib.parse import SplitResult, unquote, urlsplit, urlunsplit

from trawl.catalogue.launcher import is_web_url
from trawl.detect import _DOMAIN_SHAPE, _EMAIL, _PUBLIC_SUFFIXES, _phone_value
from trawl.models import Finding, Subject

_LEVEL_ORDER = {"strong": 0, "possible": 1, "unverified": 2}


@dataclass(slots=True)
class Match:
    level: Literal["strong", "possible", "unverified"]
    reasons: list[str]
    evidence: list[str]


def _web_parts(value: str) -> SplitResult | None:
    if not is_web_url(value):
        return None
    parts = urlsplit(value)
    try:
        _ = parts.port
    except ValueError:
        return None
    return parts


def _domain_from_url(value: str) -> str | None:
    parts = _web_parts(value)
    if parts and parts.hostname:
        return _normalized_value("domain", parts.hostname)
    return None


def _normalized_value(kind: str, value: str) -> str | None:
    value = value.strip()
    if kind == "email":
        return value.casefold() if _EMAIL.fullmatch(value) else None
    if kind == "username":
        valid = value and all(char.isprintable() and not char.isspace() and char not in "/\\" for char in value)
        return value.casefold() if valid else None
    if kind == "phone":
        return _phone_value(value, None)
    if kind == "domain":
        host = value.casefold().rstrip(".")
        if len(host) <= 253 and _DOMAIN_SHAPE.fullmatch(host):
            extracted = _PUBLIC_SUFFIXES(host)
            if extracted.domain and extracted.suffix:
                return f"{extracted.domain}.{extracted.suffix}"
        return None
    if kind == "url":
        parts = _web_parts(value)
        if parts:
            userinfo, separator, host = parts.netloc.rpartition("@")
            return urlunsplit(("", userinfo + separator + host.casefold(), parts.path.rstrip("/"),
                               parts.query, parts.fragment))
        return None
    return None


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    stripped = "".join(char for char in decomposed
                       if not unicodedata.combining(char) and not unicodedata.category(char).startswith("P"))
    return " ".join(stripped.casefold().split())


def _names_match(known: str, names: list[str]) -> bool:
    tokens = set(known.split())
    return len(tokens) >= 2 and any(tokens.issubset(_fold(name).split()) for name in names)


def _locations_match(known: str, locations: list[str]) -> bool:
    for value in locations:
        location = _fold(value)
        if known in location or (len(location) >= 4 and location in known):
            return True
    return False


def _strong_values(finding: Finding) -> dict[str, set[str]]:
    attributes = finding.attributes
    profile_urls = [url.strip() for url in attributes.get("urls", [])]
    urls = [*profile_urls, finding.url.strip()] if finding.url else profile_urls
    usernames = list(attributes.get("usernames", []))
    for url in profile_urls:
        parts = _web_parts(url)
        if parts:
            usernames.extend(unquote(segment) for segment in parts.path.split("/"))
    values = {
        "email": attributes.get("emails", []),
        "phone": attributes.get("phones", []),
        "username": usernames,
        "url": urls,
    }
    candidates = {
        kind: {normalized for value in items if (normalized := _normalized_value(kind, value)) is not None}
        for kind, items in values.items()
    }
    candidates["domain"] = {domain for url in urls if (domain := _domain_from_url(url)) is not None}
    return candidates


def score_finding(finding: Finding, subject: Subject) -> Match:
    if subject.verdicts.get(finding.id) == "rejected":
        return Match("unverified", ["finding rejected"], [])

    excluded_origins = {finding_id for finding_id, verdict in subject.verdicts.items() if verdict == "rejected"}
    excluded_origins.add(finding.id)
    facts = {fact.id: fact for fact in subject.facts
             if fact.source != "lead" or fact.from_finding not in excluded_origins}
    seeds = [seed for seed in dict.fromkeys(finding.seed_facts) if seed in facts]
    seed_usernames = {_normalized_value("username", facts[seed].value)
                      for seed in seeds if facts[seed].kind == "username"}
    candidates = _strong_values(finding)
    strong_count = medium_count = 0
    reasons: list[str] = []
    evidence: list[str] = []
    matched: set[tuple[str, str]] = set()

    for fact in facts.values():
        if fact.id in seeds:
            continue
        kind = fact.kind
        if kind == "name" or kind == "location":
            value = _fold(fact.value)
        else:
            value = _normalized_value(kind, fact.value)
        if not value or (kind, value) in matched:
            continue
        if kind == "username" and value in seed_usernames:
            continue

        if value in candidates.get(kind, ()):
            strong_count += 1
            reason = f"{kind} matches"
        elif kind == "name" and _names_match(value, finding.attributes.get("name", [])):
            medium_count += 1
            reason = "name matches"
        elif kind == "location" and _locations_match(value, finding.attributes.get("location", [])):
            medium_count += 1
            reason = "city matches"
        else:
            continue
        matched.add((kind, value))
        if reason not in reasons:
            reasons.append(reason)
        evidence.append(fact.id)

    if len(seeds) >= 2:
        strong_count += 1
        reasons.append(f"found from {len(seeds)} of your facts")
        evidence.extend(seeds)

    if strong_count >= 2 or (strong_count >= 1 and medium_count >= 1) or medium_count >= 3:
        return Match("strong", reasons, evidence)
    if strong_count + medium_count >= 1:
        return Match("possible", reasons, evidence)

    reason = "no matching facts"
    if seeds:
        kind = facts[seeds[0]].kind
        reason = "only shares the username" if kind == "username" else f"only found from your {kind}"
    return Match("unverified", [reason], [])
