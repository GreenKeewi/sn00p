import json
import re
from dataclasses import asdict, replace
from html import escape
from importlib.resources import files
from pathlib import Path

from jinja2 import Environment, FunctionLoader, select_autoescape

from trawl.catalogue.launcher import is_web_url
from trawl.catalogue.overlay import OverlayEntry, load_overlay
from trawl.models import Credit, LauncherLink, RunResult
from trawl.tools.manifest import ToolManifest, load_manifests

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


def credits_for(result: RunResult) -> list[Credit]:
    supplied = list(result.credits)
    supplied.append(replace(_FRAMEWORK_CREDIT))
    known_tools = {credit.name for credit in supplied if credit.kind == "tool"}
    if any(status.tool not in known_tools for status in result.statuses):
        manifests = load_manifests()
        for status in result.statuses:
            if status.tool not in known_tools and status.tool in manifests:
                supplied.append(_manifest_credit(manifests[status.tool]))
                known_tools.add(status.tool)

    if result.links:
        overlay = load_overlay()
        supplied.extend(_site_credit(link, overlay) for link in result.links)

    unique: dict[tuple[str, str, str], Credit] = {}
    for credit in supplied:
        unique.setdefault((credit.kind, credit.name.casefold(), credit.url), credit)
    return list(unique.values())


def _read_template(name: str) -> str:
    return files("trawl.report").joinpath("templates").joinpath(name).read_text(encoding="utf-8")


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


def write_case(result: RunResult, case_dir: Path, formats: set[str]) -> dict[str, Path]:
    invalid = formats - {"html", "json", "md"}
    if invalid:
        raise ValueError(f"unsupported report formats: {', '.join(sorted(invalid))}")

    credits = credits_for(result)
    case_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for format in ("json", "html", "md"):
        if format not in formats:
            continue
        path = case_dir / f"report.{format}"
        if format == "json":
            payload = asdict(result)
            payload["schema_version"] = 1
            payload["started_at"] = result.started_at.isoformat()
            payload["finished_at"] = result.finished_at.isoformat() if result.finished_at else None
            payload["credits"] = [asdict(credit) for credit in credits]
            content = json.dumps(payload, ensure_ascii=False, indent=2)
        else:
            content = _ENV.get_template(f"report.{format}.j2").render(result=result, credits=credits)
        path.write_text(content.rstrip() + "\n", encoding="utf-8")
        paths[format] = path
    return paths
