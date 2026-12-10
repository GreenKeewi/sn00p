import json
import re
from dataclasses import asdict, replace
from functools import lru_cache
from datetime import datetime
from html import escape
from importlib.resources import files
from pathlib import Path

from jinja2 import Environment, FunctionLoader, select_autoescape

from sn00p.catalogue.framework import _decode
from sn00p.catalogue.launcher import LinkFilters, is_web_url, links_for
from sn00p.catalogue.overlay import OverlayEntry, load_overlay
from sn00p.findings import INFRASTRUCTURE_LABELS, is_infrastructure
from sn00p.store import _finding_dict
from sn00p.models import Credit, LauncherLink, Subject, Target
from sn00p.profile import PROFILE_EMPTY, PROFILE_SECTIONS, build_profile
from sn00p.scoring import _LEVEL_ORDER, score_finding
from sn00p.tools.manifest import ToolManifest, load_manifests

_FRAMEWORK_CREDIT = Credit(
    "OSINT Framework", "lockfale", "MIT", "https://github.com/lockfale/OSINT-Framework", "catalogue"
)


def _manifest_credit(manifest: ToolManifest) -> Credit:
    return Credit(manifest.name, manifest.author, manifest.license, manifest.repo, "tool")


def _overlay_credit(entry: OverlayEntry) -> Credit:
    extra = entry.extra
    assert extra is not None
    return Credit(
        extra.name,
        entry.credit_author or "Author not listed",
        entry.credit_license or "License not listed",
        extra.url,
        "site",
    )


def available_credits() -> list[Credit]:
    return [
        replace(_FRAMEWORK_CREDIT),
        *(_manifest_credit(manifest) for manifest in load_manifests().values()),
        *(_overlay_credit(entry) for entry in load_overlay() if entry.extra is not None),
    ]


def _site_credit(link: LauncherLink, overlay: list[OverlayEntry]) -> Credit:
    for entry in overlay:
        if entry.extra is not None:
            if link.source == "overlay" and (entry.extra.name, entry.extra.category_path) == (link.name, link.category_path):
                return _overlay_credit(entry)
            continue
        if link.source != "framework":
            continue
        matches = entry.match_name == link.name or entry.match_url == link.url
        if link.filled and not matches:
            for template in entry.query_template.values():
                prefix, placeholder, suffix = template.partition("{value}")
                if placeholder and link.url.startswith(prefix) and link.url.endswith(suffix):
                    matches = True
                    break
        if matches:
            return Credit(
                link.name,
                entry.credit_author or "Author not listed",
                entry.credit_license or "License not listed",
                entry.match_url or link.url,
                "site",
            )
    return Credit(link.name, "Author not listed", "License not listed", link.url, "site")


@lru_cache(maxsize=1)
def _snapshot_catalogue() -> tuple:
    snapshot = files("sn00p.catalogue").joinpath("data").joinpath("arf.snapshot.json")
    return tuple(_decode(snapshot.read_bytes()))


INFRASTRUCTURE_SHOWN = 200  # per kind in html/md; report.json always has everything


def _report_links(subject: Subject, overlay: list[OverlayEntry]) -> list[LauncherLink]:
    if not subject.facts:
        return []
    catalogue = list(_snapshot_catalogue())
    links: dict[tuple[str, str, tuple[str, ...]], LauncherLink] = {}
    for fact in subject.facts:
        target = Target(fact.kind, fact.value, fact.value)
        for link in links_for(target, catalogue, overlay, LinkFilters()):
            links.setdefault((link.name, link.url, link.category_path), link)
    return list(links.values())


def _credits(subject: Subject, links: list[LauncherLink], overlay: list[OverlayEntry]) -> list[Credit]:
    tools = {status.tool for run in subject.runs for status in run.statuses}
    tools.update(source for finding in subject.findings for source in finding.sources)
    manifests = load_manifests() if tools else {}
    supplied = [
        replace(_FRAMEWORK_CREDIT),
        *(_manifest_credit(manifests[name]) for name in sorted(tools) if name in manifests),
        *(_site_credit(link, overlay) for link in links),
    ]

    unique: dict[tuple[str, str, str], Credit] = {}
    for credit in supplied:
        unique.setdefault((credit.kind, credit.name.casefold(), credit.url), credit)
    return list(unique.values())


def credits_for(subject: Subject) -> list[Credit]:
    overlay = load_overlay()
    return _credits(subject, _report_links(subject, overlay), overlay)


def _read_template(name: str) -> str:
    return files("sn00p.report").joinpath("templates").joinpath(name).read_text(encoding="utf-8")


def _markdown_text(value: str) -> str:
    return re.sub(r"([\\`*_\[\]#!|~])", r"\\\1", escape(" ".join(str(value).splitlines()), quote=False))


_ENV = Environment(
    loader=FunctionLoader(_read_template),
    autoescape=select_autoescape(enabled_extensions=("html.j2",)),
    trim_blocks=True,
    lstrip_blocks=True,
)
_ENV.filters["md"] = _markdown_text
_ENV.filters["web_url"] = is_web_url


def write_subject_report(subject: Subject, dir: Path, formats: set[str]) -> dict[str, Path]:
    invalid = formats - {"html", "json", "md"}
    if invalid:
        raise ValueError(f"unsupported report formats: {', '.join(sorted(invalid))}")

    overlay = load_overlay()
    links = _report_links(subject, overlay)
    credits = _credits(subject, links, overlay)
    findings = []
    infrastructure: dict[str, list[dict]] = {}
    for finding in subject.findings:
        if is_infrastructure(finding):
            infrastructure.setdefault(finding.kind, []).append(
                {"id": finding.id, "value": finding.value, "url": finding.url, "sources": finding.sources,
                 "attributes": finding.attributes, "seed_facts": finding.seed_facts}
            )
            continue
        verdict = subject.verdicts.get(finding.id, "unreviewed")
        if verdict != "rejected":
            match = score_finding(finding, subject)
            findings.append(dict(_finding_dict(finding), **asdict(match), verdict=verdict))
    findings.sort(key=lambda finding: (finding["verdict"] != "confirmed", _LEVEL_ORDER[finding["level"]]))

    profile = build_profile(subject)
    dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for format in ("json", "html", "md"):
        if format not in formats:
            continue
        path = dir / f"report.{format}"
        if format == "json":
            payload = asdict(replace(subject, findings=[]))  # findings are added below, already as dicts
            payload["profile"] = asdict(profile)
            payload["findings"] = findings
            payload["infrastructure"] = infrastructure
            payload["verdicts"] = {finding["id"]: finding["verdict"] for finding in findings}
            payload["links"] = [asdict(link) for link in links]
            payload["credits"] = [asdict(credit) for credit in credits]
            big = len(subject.findings) > 2000
            content = json.dumps(payload, default=datetime.isoformat, ensure_ascii=False, indent=None if big else 2)
        else:
            content = _ENV.get_template(f"report.{format}.j2").render(
                subject=subject, findings=findings, links=links, credits=credits,
                profile=profile, profile_sections=PROFILE_SECTIONS, profile_empty=PROFILE_EMPTY,
                infrastructure=infrastructure, infrastructure_labels=INFRASTRUCTURE_LABELS,
                infrastructure_shown=INFRASTRUCTURE_SHOWN,
            )
        path.write_text(content.rstrip() + "\n", encoding="utf-8")
        paths[format] = path
    return paths
