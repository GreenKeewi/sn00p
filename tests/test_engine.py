import asyncio
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from sn00p import engine
from sn00p.leads import leads_for
from sn00p.models import Finding
from sn00p.proxy import ProxySettings
from sn00p.report import render
from sn00p.store import create_subject, delete_subject, load_subject
from sn00p.tools import runner
from sn00p.tools.manifest import load_manifests

FIXTURES = Path(__file__).parent / "fixtures"
OPTIONS = engine.EngineOptions(None, None, set(), ProxySettings(None), 2)


@pytest.fixture
def subject_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("SN00P_HOME", str(tmp_path / "home"))
    return create_subject("Jordan Lee", tmp_path)[1]


def test_run_fact_writes_subject_with_links_only_kind(subject_dir):
    fact = engine.add_fact(subject_dir, "crypto", "0x" + "0" * 40)
    run = asyncio.run(engine.run_fact(subject_dir, fact.id, OPTIONS, lambda _: None))

    report = json.loads((subject_dir / "report.json").read_bytes())
    assert run.statuses == []
    assert report["runs"][0]["fact_id"] == fact.id
    assert report["links"]
    assert any(credit["name"] == "OSINT Framework" for credit in report["credits"])


def test_running_fact_blocks_delete_between_writes(subject_dir, monkeypatch):
    fact = engine.add_fact(subject_dir, "name", "Jordan Lee")

    async def run_tools(*_):
        with pytest.raises(OSError, match="This subject is open in another sn00p window"):
            delete_subject(subject_dir, cases_dir=subject_dir.parent)

    monkeypatch.setattr(engine, "run_tools", run_tools)
    run = asyncio.run(engine.run_fact(subject_dir, fact.id, OPTIONS, lambda _: None))
    assert load_subject(subject_dir).runs == [run]


def test_run_fact_sets_seed_and_merges_existing(subject_dir, monkeypatch, tmp_path):
    manifest_dir = tmp_path / "manifests"
    manifest_dir.mkdir()
    (manifest_dir / "sample.yaml").write_bytes((FIXTURES / "manifests" / "good.yaml").read_bytes())
    sample = load_manifests(manifest_dir)["Sample Utility"]
    sample = replace(sample, command=["{exe}", str(FIXTURES / "fake_tools" / "ok_json.py"), "{value}"])
    manifests = {sample.name: sample, "missing": replace(sample, name="missing"),
                 "unsupported": replace(sample, name="unsupported"), "filtered": replace(sample, name="filtered")}
    monkeypatch.setattr(engine, "load_manifests", lambda: manifests)
    monkeypatch.setattr(render, "load_manifests", lambda: manifests)
    monkeypatch.setattr(runner, "executable_for", lambda _: Path(sys.executable))
    monkeypatch.setattr(runner, "is_installed", lambda manifest: manifest is sample)
    monkeypatch.setattr(runner, "is_supported", lambda manifest: manifest.name != "unsupported")

    def parse(run, path, code):
        assert code == 0
        username = json.loads((path / "stdout.txt").read_bytes())["value"]
        return [Finding("account", "https://example.com/jordan", None, 0.8, [run.manifest.name], None,
                        attributes={"usernames": [username], "emails": ["j@lee.dev"]})]

    monkeypatch.setattr(runner, "_parse_findings", parse)
    opts = replace(OPTIONS, skip={"filtered"})
    facts = [engine.add_fact(subject_dir, "username", value) for value in ("jlee", "jordan")]
    observed = []
    for fact in facts:
        run = asyncio.run(engine.run_fact(subject_dir, fact.id, opts, observed.append))
        assert {status.tool: status.state for status in run.statuses} == {
            sample.name: "ok", "missing": "skipped", "unsupported": "unavailable", "filtered": "skipped",
        }
        assert (subject_dir / run.raw_dir).is_dir()

    subject = load_subject(subject_dir)
    finding, = subject.findings
    assert finding.seed_facts == [fact.id for fact in facts]
    assert finding.attributes == {"usernames": ["jlee", "jordan"], "emails": ["j@lee.dev"]}
    assert [lead.value for lead in leads_for(subject)] == ["j@lee.dev"]
    assert any(event.status and event.status.tool == "missing" for event in observed)
    assert sample.repo in (subject_dir / "report.html").read_text(encoding="utf-8")


def test_add_fact_deduplicates_and_updates_report(subject_dir):
    fact = engine.add_fact(subject_dir, "email", " J@lee.dev ")
    assert engine.add_fact(subject_dir, "email", "j@lee.dev") == fact
    assert load_subject(subject_dir).facts == [fact]
    assert "J@lee.dev" in (subject_dir / "report.json").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        engine.add_fact(subject_dir, "name", "  ")


def test_remove_fact_keeps_findings_drops_seed(subject_dir):
    fact = engine.add_fact(subject_dir, "username", "jlee")
    finding = Finding("account", "example.com/jlee", None, 0.8, [], None, seed_facts=[fact.id])
    engine.update_subject(subject_dir, lambda subject: subject.findings.append(finding))

    engine.remove_fact(subject_dir, fact.id)
    engine.remove_fact(subject_dir, fact.id)  # Another session may already have removed it.

    subject = load_subject(subject_dir)
    assert not subject.facts
    assert subject.findings[0].id == finding.id
    assert not subject.findings[0].seed_facts
    assert not json.loads((subject_dir / "report.json").read_bytes())["facts"]


def test_set_verdict_persists(subject_dir):
    finding = Finding("account", "example.com/jlee", None, 0.8, [], None)
    engine.update_subject(subject_dir, lambda subject: subject.findings.append(finding))

    engine.set_verdict(subject_dir, finding.id, "rejected")

    assert load_subject(subject_dir).verdicts == {finding.id: "rejected"}
    assert not json.loads((subject_dir / "report.json").read_bytes())["findings"]


def test_active_mode_follows_subject_toggle_and_override(subject_dir, monkeypatch):
    seen = []
    real_plan = engine.plan_run
    monkeypatch.setattr(engine, "plan_run", lambda target, manifests, opts: (seen.append(opts.active), real_plan(target, manifests, opts))[1])
    fact = engine.add_fact(subject_dir, "domain", "example.com")

    asyncio.run(engine.run_fact(subject_dir, fact.id, OPTIONS, lambda _: None))
    engine.update_subject(subject_dir, lambda subject: setattr(subject, "active", True))
    asyncio.run(engine.run_fact(subject_dir, fact.id, OPTIONS, lambda _: None))
    asyncio.run(engine.run_fact(subject_dir, fact.id, replace(OPTIONS, active=False), lambda _: None))
    assert seen == [False, True, False]
