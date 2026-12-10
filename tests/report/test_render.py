import json
from datetime import datetime, timezone
from types import SimpleNamespace

from typer.testing import CliRunner

from trawl.cli import app
from trawl.models import Credit, Finding, LauncherLink, RunResult, Target, ToolStatus
from trawl.report import render
from trawl.report.render import credits_for, write_case


def _result(raw="torvalds"):
    return RunResult(
        target=Target("username", raw, raw),
        started_at=datetime(2026, 12, 9, 13, 0, tzinfo=timezone.utc),
        finished_at=None,
        findings=[Finding("account", "torvalds", "https://github.com/torvalds", 1.0, ["Sample Tool"], None)],
        statuses=[ToolStatus("Sample Tool", "ok", "Finished", 0.2)],
        links=[LauncherLink("GitHub profile", "https://github.com/torvalds", True, None,
                            ("Username", "Overlay"), "free", False, "passive", "live", "overlay", None)],
        suggestions=[],
        credits=[Credit("Sample Tool", "Example Author", "Apache-2.0", "https://example.com/tool", "tool")],
        proxy_used=False,
        interrupted=False,
    )


def test_reports_include_credits(tmp_path):
    result = _result()
    paths = write_case(result, tmp_path / "sample-case", {"html", "json", "md"})

    assert {path.name for path in paths.values()} == {"report.html", "report.json", "report.md"}
    for path in paths.values():
        contents = path.read_text(encoding="utf-8")
        for text in ("Sample Tool", "Example Author", "Apache-2.0", "GitHub profile",
                     "https://github.com/", "OSINT Framework", "lockfale", "MIT"):
            assert text in contents
    data = json.loads(paths["json"].read_bytes())
    assert data["schema_version"] == 1
    assert data["started_at"] == "2026-12-09T13:00:00+00:00"
    assert data["finished_at"] is None
    assert len(result.credits) == 1


def test_html_has_no_external_urls_except_links(tmp_path):
    content = write_case(_result(), tmp_path, {"html"})["html"].read_text(encoding="utf-8")

    assert "<script src=" not in content
    assert "<link href=http" not in content
    assert "https://github.com/torvalds" in content


def test_report_marks_interrupted_and_proxy(tmp_path):
    result = _result()
    result.interrupted = result.proxy_used = True
    paths = write_case(result, tmp_path, {"html", "json", "md"})

    for kind in ("html", "md"):
        content = paths[kind].read_text(encoding="utf-8").lower()
        assert "interrupted" in content and "proxy used" in content
    data = json.loads(paths["json"].read_bytes())
    assert data["interrupted"] is data["proxy_used"] is True


def test_raw_target_html_escaped(tmp_path):
    result = _result("<script>alert(1)</script>")
    result.findings[0].url = "javascript:alert(1)"

    paths = write_case(result, tmp_path, {"html", "md"})
    html = paths["html"].read_text(encoding="utf-8")
    markdown = paths["md"].read_text(encoding="utf-8")
    assert "&lt;script&gt;" in html
    assert "<script>" not in html
    assert "<script>" not in markdown
    assert 'href="javascript:' not in html


def test_credits_adds_manifest_and_unlisted_site(monkeypatch):
    result = _result()
    result.credits.clear()
    result.links.append(LauncherLink(
        "Unlisted Site", "https://site.example.com/", False, None, ("Username",),
        None, None, None, None, "framework", None,
    ))
    monkeypatch.setattr(render, "load_manifests", lambda: {
        "Sample Tool": SimpleNamespace(name="Sample Tool", author="Example Author", license="MIT",
                                       repo="https://example.com/sample-tool"),
        "Unused Tool": SimpleNamespace(name="Unused Tool", author="Another Author", license="MIT",
                                       repo="https://example.com/unused-tool"),
    })

    credits = credits_for(result)

    assert "Unused Tool" not in {credit.name for credit in credits}
    site = next(credit for credit in credits if credit.name == "Unlisted Site")
    assert site.url == "https://site.example.com/"
    assert site.license == "License not listed"
    tool = next(credit for credit in credits if credit.name == "Sample Tool")
    assert tool.url == "https://example.com/sample-tool"


def test_credits_cli_discovers_manifests(monkeypatch):
    monkeypatch.setattr(render, "load_manifests", lambda: {
        "Sample Tool": SimpleNamespace(name="Sample Tool", author="Example Author", license="MIT",
                                       repo="https://example.com/sample-tool"),
    })

    result = CliRunner().invoke(app, ["credits", "sample tool"])

    assert result.exit_code == 0, result.output
    assert "Sample Tool" in result.stdout
    assert "Example Author" in result.stdout
    assert "MIT" in result.stdout


def test_markdown_does_not_embed_malformed_link(tmp_path):
    result = _result()
    result.links[0].url = "https://example.com/>broken"

    markdown = write_case(result, tmp_path, {"md"})["md"].read_text(encoding="utf-8")

    assert "<https://example.com/>broken>" not in markdown
