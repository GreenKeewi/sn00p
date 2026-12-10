from dataclasses import dataclass

from sn00p.detect import detect
from sn00p.findings import is_infrastructure
from sn00p.models import Subject, Target
from sn00p.scoring import _LEVEL_ORDER, _domain_from_url, _normalized_value, score_finding

# URLs become domain leads below (never raw URL leads: a link to a big platform would
# otherwise queue tools against that platform).
_ATTRIBUTES = {"emails": "email", "usernames": "username", "phones": "phone"}
_PLATFORMS = {
    "github.com", "twitter.com", "x.com", "instagram.com", "facebook.com",
    "linkedin.com", "youtube.com", "reddit.com", "t.me", "tiktok.com",
}


@dataclass(slots=True)
class Lead:
    kind: str
    value: str
    from_finding: str
    from_level: str


def _lead_target(kind: str, value: str) -> tuple[Target, str] | None:
    try:
        target = detect(value, forced=kind)
    except ValueError:
        return None
    # Forced detection preserves input even when it is invalid for that kind.
    normalized = _normalized_value(kind, target.value)
    return (target, normalized) if normalized is not None else None


def leads_for(subject: Subject) -> list[Lead]:
    existing = {(fact.kind, _normalized_value(fact.kind, fact.value)) for fact in subject.facts}
    leads: dict[tuple[str, str], Lead] = {}
    for finding in subject.findings:
        if subject.verdicts.get(finding.id) == "rejected" or is_infrastructure(finding):
            continue
        level = score_finding(finding, subject).level
        candidates = [(kind, value) for attribute, kind in _ATTRIBUTES.items()
                      for value in finding.attributes.get(attribute, [])]
        if finding.kind in {"email", "phone"}:  # e.g. an address theHarvester found at their domain
            candidates.append((finding.kind, finding.value))
        for url in finding.attributes.get("urls", []):
            domain = _domain_from_url(url.strip())
            if domain and domain not in _PLATFORMS:
                candidates.append(("domain", domain))

        for kind, value in candidates:
            validated = _lead_target(kind, value)
            if validated is None:
                continue
            target, normalized = validated
            key = kind, normalized
            previous = leads.get(key)
            if key not in existing and (previous is None or _LEVEL_ORDER[level] < _LEVEL_ORDER[previous.from_level]):
                leads[key] = Lead(kind, target.value, finding.id, level)
    return sorted(leads.values(), key=lambda lead: _LEVEL_ORDER[lead.from_level])
