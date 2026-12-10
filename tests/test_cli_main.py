import json
import signal
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from sn00p import cli, engine
from sn00p.models import Finding, LauncherLink
from sn00p.report import render
from sn00p.store import load_subject
from sn00p.tools import runner
from sn00p.tools.installer import InstallResult
from sn00p.tools.manifest import load_manifests

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def invoke(tmp_path, monkeypatch):
    monkeypatch.setenv("SN00P_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli.updates, "cached_notice", lambda: None)
    return lambda *args: CliRunner().invoke(cli.app, list(args), terminal_width=120)


@pytest.fixture
def fake_manifest(tmp_path, monkeypatch):
    manifest_dir = tmp_path / "manifests"
    manifest_dir.mkdir()
    (manifest_dir / "sample.yaml").write_bytes((FIXTURES / "manifests" / "good.yaml").read_bytes())
    sample = load_manifests(manifest_dir)["Sample Utility"]
    sample = replace(sample, name="sample", command=["{exe}", str(FIXTURES / "fake_tools" / "ok_json.py"), "{value}"])
    manifests = {sample.name: sample}
    monkeypatch.setattr(engine, "load_manifests", lambda: manifests)
    monkeypatch.setattr(render, "load_manifests", lambda: manifests)
    monkeypatch.setattr(runner, "executable_for", lambda _: Path(sys.executable))
    return manifests


def test_one_shot_cli_creates_subject_folder(invoke, tmp_path):
    result = invoke("torvalds")

    assert result.exit_code == 0, result.output
    directory = tmp_path / "home" / "cases" / "torvalds"
    assert load_subject(directory).facts[0].kind == "username"
    assert {path.suffix for path in directory.glob("report.*")} == {".html", ".md", ".json"}
    assert "see report for all" in result.output
    assert "Credits:" in result.output


def test_one_shot_update_notice_goes_to_stderr_and_respects_run_proxy(invoke, monkeypatch):
    notice = "sn00p 0.2.0 is out · run sn00p update"
    monkeypatch.setattr(cli.updates, "cached_notice", lambda: notice)
    result = invoke("Jordan Lee")
    assert result.exit_code == 0
    assert notice not in result.stdout
    assert notice in result.stderr
    result = invoke("Jordan Lee", "--proxy", "http://localhost:8080")
    assert result.exit_code == 0
    assert notice not in result.stderr


def test_links_use_the_available_width_in_narrow_terminals(capsys):
    link = LauncherLink("Certificate Transparency search", "https://crt.sh/?q=example.com", True, None,
                        ("Domain Name",), "free", False, "passive", "live", "overlay", None)
    cli._print_links([link], show_all=True, console=Console(width=44))

    assert link.url in capsys.readouterr().out


def test_cli_subject_flag_appends_fact(invoke, tmp_path):
    assert invoke("Jordan Lee").exit_code == 0
    directory = tmp_path / "home" / "cases" / "jordan-lee"
    result = invoke("--subject", str(directory), "j@lee.dev")

    assert result.exit_code == 0, result.output
    assert [fact.value for fact in load_subject(directory).facts] == ["Jordan Lee", "j@lee.dev"]
    report = json.loads((directory / "report.json").read_bytes())
    assert any("j%40lee.dev" in link["url"] for link in report["links"])
    assert any(link["paste_hint"] == "Paste name: Jordan Lee" for link in report["links"])


def test_cli_routes_subcommands_vs_target(invoke, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "load_framework", lambda: type("Catalogue", (), {"notice": None, "entries": []})())
    assert invoke("links", "torvalds").exit_code == 0
    assert invoke("tools", "list").exit_code == 0
    assert "OSINT Framework" in invoke("credits").output
    assert "concurrency" in invoke("config", "get").output
    launched = []
    monkeypatch.setattr("sn00p.tui.run_tui", lambda subject_dir=None, web=False: launched.append((subject_dir, web)))
    assert invoke("tui", "--web", "--subject", str(tmp_path)).exit_code == 0
    assert invoke().exit_code == 0
    assert launched == [(tmp_path, True), (None, False)]
    assert invoke("--", "tools").exit_code == 0
    assert load_subject(tmp_path / "home" / "cases" / "tools").label == "tools"


def test_non_tty_does_not_prompt(invoke, fake_manifest, monkeypatch):
    monkeypatch.setattr(cli, "install", lambda *args, **kwargs: pytest.fail("unexpected install"))
    result = invoke("torvalds")

    assert result.exit_code == 0, result.output
    assert "not installed" in result.output
    assert "Install now?" not in result.output


def test_tty_prompts_once_for_missing_tools(invoke, fake_manifest, monkeypatch):
    fake_manifest["other"] = replace(fake_manifest["sample"], name="other")
    prompts = []
    monkeypatch.setattr(cli.typer, "get_text_stream", lambda _: type("TTY", (), {"isatty": lambda self: True})())
    monkeypatch.setattr(cli.typer, "confirm", lambda prompt, **kwargs: prompts.append((prompt, kwargs)) or False)
    result = invoke("torvalds")

    assert result.exit_code == 0, result.output
    assert prompts == [("2 tools needed (sample, other). Install now?", {"default": True})]


def test_yes_installs_and_runs_with_configured_proxy(invoke, fake_manifest, monkeypatch, tmp_path):
    installed = []
    monkeypatch.setattr(runner, "is_installed", lambda _: bool(installed))
    monkeypatch.setattr(runner, "_parse_findings", lambda *_: [])

    def install(manifest, *, proxy, progress):
        installed.append((manifest.name, proxy.url))
        return InstallResult(True, manifest.version, "installed")

    monkeypatch.setattr(cli, "install", install)
    assert invoke("config", "set", "proxy", "socks5://localhost:9050").exit_code == 0
    result = invoke("torvalds", "--yes", "--format", "json")

    assert result.exit_code == 0, result.output
    assert installed == [("sample", "socks5://localhost:9050")]
    directory = tmp_path / "home" / "cases" / "torvalds"
    assert [path.name for path in directory.glob("report.*")] == ["report.json"]
    assert load_subject(directory).runs[0].statuses[0].state == "ok"


@pytest.mark.parametrize("args", [("torvalds", "--type", "bad"), (" ",), ("torvalds", "--format", "bad")])
def test_bad_input_exit_2(invoke, args):
    assert invoke(*args).exit_code == 2


def test_interrupt_writes_partial_report(invoke, fake_manifest, monkeypatch, tmp_path):
    fake_manifest["sleep"] = replace(fake_manifest["sample"], name="sleep", timeout_s=10,
                                     command=["{exe}", str(FIXTURES / "fake_tools" / "sleep_forever.py"), "30"])
    monkeypatch.setattr(runner, "is_installed", lambda _: True)
    monkeypatch.setattr(runner, "_parse_findings", lambda *_: [
        Finding("account", "https://example.com/jlee", None, 0.8, ["sample"], None,
                attributes={"emails": ["j@lee.dev"]}),
    ])
    line = cli._print_tool_event
    seen = set()

    def interrupt(console, event):
        line(console, event)
        seen.add((event.tool, event.phase))
        if {("sleep", "start"), ("sample", "done")} <= seen and ("sleep", "done") not in seen:
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(cli, "_print_tool_event", interrupt)
    result = invoke("jlee")

    assert result.exit_code == 130, result.output
    directory = tmp_path / "home" / "cases" / "jlee"
    subject = load_subject(directory)
    assert subject.runs[0].interrupted
    assert {status.state for status in subject.runs[0].statuses} == {"ok", "interrupted"}
    assert subject.findings[0].seed_facts == [subject.facts[0].id]
    assert json.loads((directory / "report.json").read_bytes())["runs"][0]["interrupted"]
    assert "unverified" in result.output and "only shares the username" in result.output
    assert f'sn00p --subject "{directory}" j@lee.dev' in result.output
