import json
from datetime import datetime, timezone
from types import SimpleNamespace

from typer.testing import CliRunner

from sn00p.cli import app
from sn00p.models import Fact, Finding, RunRecord, Subject, ToolStatus
from sn00p.report import render
from sn00p.report.render import credits_for, write_subject_report


def _subject(label="torvalds"):
    now = datetime(2026, 12, 9, 13, 0, tzinfo=timezone.utc)
    return Subject(
        id="jordan",
        label=label,
        created_at=now,
        facts=[Fact("first", "username", "torvalds", "user", None, now)],
        findings=[Finding("account", "torvalds", "https://github.com/torvalds", 1.0, ["Sample Tool"], None)],
        verdicts={},
        runs=[RunRecord("run1", "first", now, None,
                        [ToolStatus("Sample Tool", "ok", "Finished", 0.2)],
                        False, False, "runs/run1/raw")],
    )


def test_reports_include_credits(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "load_manifests", lambda: {
        "Sample Tool": SimpleNamespace(name="Sample Tool", author="Example Author", license="Apache-2.0",
                                       repo="https://example.com/tool"),
    })
    subject = _subject()
    paths = write_subject_report(subject, tmp_path / "sample-case", {"html", "json", "md"})

    assert {path.name for path in paths.values()} == {"report.html", "report.json", "report.md"}
    for path in paths.values():
        contents = path.read_text(encoding="utf-8")
        for text in ("Sample Tool", "Example Author", "Apache-2.0", "GitHub profile",
                     "https://github.com/", "OSINT Framework", "lockfale", "MIT"):
            assert text in contents
    data = json.loads(paths["json"].read_bytes())
    assert data["schema_version"] == 1
    assert data["created_at"] == "2026-12-09T13:00:00+00:00"
    assert data["runs"][0]["finished_at"] is None


def test_html_has_no_external_urls_except_links(tmp_path):
    content = write_subject_report(_subject(), tmp_path, {"html"})["html"].read_text(encoding="utf-8")

    assert "<script src=" not in content
    assert "<link href=http" not in content
    assert "https://github.com/torvalds" in content


def test_report_marks_interrupted_and_proxy(tmp_path):
    subject = _subject()
    subject.runs[0].interrupted = subject.runs[0].proxy_used = True
    paths = write_subject_report(subject, tmp_path, {"html", "json", "md"})

    for kind in ("html", "md"):
        content = paths[kind].read_text(encoding="utf-8").lower()
        assert "interrupted" in content and "proxy used" in content
    data = json.loads(paths["json"].read_bytes())
    assert data["runs"][0]["interrupted"] is data["runs"][0]["proxy_used"] is True


def test_subject_label_html_escaped(tmp_path):
    subject = _subject("<script>alert(1)</script>")
    subject.findings[0].url = "javascript:alert(1)"

    paths = write_subject_report(subject, tmp_path, {"html", "md"})
    html = paths["html"].read_text(encoding="utf-8")
    markdown = paths["md"].read_text(encoding="utf-8")
    assert "&lt;script&gt;" in html
    assert "<script>" not in html
    assert "<script>" not in markdown
    assert 'href="javascript:' not in html


def test_credits_adds_manifest_and_unlisted_site(monkeypatch):
    subject = _subject()
    monkeypatch.setattr(render, "load_manifests", lambda: {
        "Sample Tool": SimpleNamespace(name="Sample Tool", author="Example Author", license="MIT",
                                       repo="https://example.com/sample-tool"),
        "Unused Tool": SimpleNamespace(name="Unused Tool", author="Another Author", license="MIT",
                                       repo="https://example.com/unused-tool"),
    })

    credits = credits_for(subject)

    assert "Unused Tool" not in {credit.name for credit in credits}
    site = next(credit for credit in credits if credit.kind == "site" and credit.license == "License not listed")
    assert site.url.startswith(("http://", "https://"))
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
    subject = _subject()
    subject.findings[0].url = "https://example.com/>broken"

    markdown = write_subject_report(subject, tmp_path, {"md"})["md"].read_text(encoding="utf-8")

    assert "<https://example.com/>broken>" not in markdown


def test_reports_put_profile_first_and_link_confirmed_sources(tmp_path):
    subject = _subject()
    url = "https://example.org/jordan"
    photo = "https://example.org/avatar.png"
    finding = Finding("account", url, url, 1, ["maigret"], None, attributes={"site": ["Example"], "image": [photo]})
    subject.findings = [finding]
    subject.verdicts = {finding.id: "confirmed"}
    paths = write_subject_report(subject, tmp_path, {"html", "md", "json"})
    html = paths["html"].read_text(encoding="utf-8")
    md = paths["md"].read_text(encoding="utf-8")
    assert html.index("<h2>Profile</h2>") < html.index("<h2>Findings</h2>")
    assert md.index("## Profile") < md.index("## Findings")
    assert f'href="{photo}"' in html and f"<{photo}>" in md
    profile = json.loads(paths["json"].read_text(encoding="utf-8"))["profile"]
    assert profile["sections"]["websites"][0] == {
        "value": "Example", "url": url, "sources": [{"label": "example.org", "url": url}],
    }


def test_report_omits_rejected_and_orders_confirmed_first(tmp_path):
    subject = _subject()
    pending = subject.findings[0]
    pending.value = "Pending profile"
    confirmed = Finding("account", "Confirmed profile", None, 0.1, [], None)
    rejected = Finding("account", "Rejected profile", None, 1.0, [], None)
    subject.findings.extend([confirmed, rejected])
    subject.verdicts = {confirmed.id: "confirmed", rejected.id: "rejected"}

    paths = write_subject_report(subject, tmp_path, {"html", "json", "md"})

    for kind in ("html", "md"):
        content = paths[kind].read_text(encoding="utf-8")
        assert content.index(confirmed.value) < content.index(pending.value)
        assert rejected.value not in content
        assert "unverified" in content
    data = json.loads(paths["json"].read_bytes())
    assert [finding["id"] for finding in data["findings"]] == [confirmed.id, pending.id]
    assert data["findings"][0]["verdict"] == "confirmed"
    assert rejected.id not in data["verdicts"]


def test_reports_sort_unreviewed_by_match_level_and_include_reasons(tmp_path):
    subject = _subject()
    subject.facts.extend([
        Fact("name", "name", "Jordan Lee", "user", None, subject.created_at),
        Fact("email", "email", "jordan@example.com", "user", None, subject.created_at),
    ])
    weak = subject.findings[0]
    weak.seed_facts = ["first"]
    strong = Finding("account", "Corroborated profile", None, 0.5, [], None,
                     attributes={"name": ["Jordan Lee"], "emails": ["jordan@example.com"]})
    subject.findings.append(strong)

    paths = write_subject_report(subject, tmp_path, {"html", "json", "md"})

    for kind in ("html", "md"):
        content = paths[kind].read_text(encoding="utf-8").split("Findings", 1)[1]
        assert content.index(strong.value) < content.index(weak.value)
        for text in ("strong", "unverified", "name matches", "email matches", "only shares the username"):
            assert text in content
    data = json.loads(paths["json"].read_bytes())
    assert [(finding["level"], finding["reasons"]) for finding in data["findings"]] == [
        ("strong", ["name matches", "email matches"]), ("unverified", ["only shares the username"]),
    ]


def test_infrastructure_is_summarised_and_capped_but_complete_in_json(tmp_path):
    subject = _subject()
    subject.findings = [
        Finding("subdomain", f"h{i}.example.com", None, 0.5, ["subfinder"], None, id=f"s{i}")
        for i in range(render.INFRASTRUCTURE_SHOWN + 5)
    ]
    paths = write_subject_report(subject, tmp_path, {"html", "json", "md"})
    html = paths["html"].read_text(encoding="utf-8")
    assert f"{render.INFRASTRUCTURE_SHOWN + 5} subdomains" in html
    assert f"h{render.INFRASTRUCTURE_SHOWN + 4}.example.com" not in html
    assert "full list is in report.json" in paths["md"].read_text(encoding="utf-8")
    report = json.loads(paths["json"].read_bytes())
    assert len(report["infrastructure"]["subdomain"]) == render.INFRASTRUCTURE_SHOWN + 5
    assert report["findings"] == []  # not scored as findings about the person
