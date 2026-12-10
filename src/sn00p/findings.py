from dataclasses import replace

from sn00p.detect import detect
from sn00p.models import Finding, Target, _normalized, finding_id as finding_id

_SUGGESTED_KINDS = {"email", "domain", "username", "phone", "ip"}


def merge_findings(findings: list[Finding]) -> list[Finding]:
    merged: dict[tuple[str, str], Finding] = {}
    for finding in findings:
        key = finding.kind, _normalized(finding.kind, finding.value)
        existing = merged.get(key)
        if existing is None:
            merged[key] = replace(
                finding,
                sources=sorted(set(finding.sources)),
                attributes={name: list(dict.fromkeys(values)) for name, values in finding.attributes.items()},
                seed_facts=list(dict.fromkeys(finding.seed_facts)),
            )
            continue
        existing.sources = sorted(set(existing.sources).union(finding.sources))
        existing.confidence = max(existing.confidence, finding.confidence)
        for name, values in finding.attributes.items():
            existing.attributes[name] = list(dict.fromkeys([*existing.attributes.get(name, []), *values]))
        existing.seed_facts = list(dict.fromkeys([*existing.seed_facts, *finding.seed_facts]))
        if existing.url is None:
            existing.url = finding.url
    return list(merged.values())


def suggest_next(target: Target, findings: list[Finding]) -> list[Target]:
    suggestions = []
    seen: set[tuple[str, str]] = set()
    for finding in findings:
        if finding.kind not in _SUGGESTED_KINDS:
            continue
        suggested = detect(finding.value, forced=finding.kind)
        value = _normalized(suggested.kind, suggested.value)
        key = suggested.kind, value
        if not value or value == _normalized(suggested.kind, target.value) or key in seen:
            continue
        suggestions.append(suggested)
        seen.add(key)
        if len(suggestions) == 10:
            break
    return suggestions


# Results about systems rather than the person: listed and counted, not scored or used for leads.
INFRASTRUCTURE_KINDS = {"subdomain", "ip", "lookalike_domain", "search_link"}
INFRASTRUCTURE_LABELS = {
    "subdomain": "subdomains", "ip": "IP addresses", "lookalike_domain": "lookalike domains",
    "search_link": "search links",
}


def is_infrastructure(finding: Finding) -> bool:
    return finding.kind in INFRASTRUCTURE_KINDS
