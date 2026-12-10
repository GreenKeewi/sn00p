import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sn00p import cli, engine, store
from sn00p.models import Finding, ToolStatus
from sn00p.store import load_subject, update_subject


@pytest.fixture
def invoke(tmp_path, monkeypatch):
    monkeypatch.setenv("SN00P_HOME", str(tmp_path / "home"))
    return lambda *args: CliRunner().invoke(cli.app, ["subject", *args], terminal_width=120)


@pytest.fixture
def runs(monkeypatch):
    seen = []

    def plan(target, manifests, options):
        seen.append((target.kind, options.active, options.proxy.url))
        return [], [ToolStatus("sherlock", "ok", "", 0.1)]

    async def run_tools(planned, options, handle, on_event):
        assert planned == []
        if seen[-1][0] == "username":
            handle.findings.append(Finding(
                "account", "https://example.com/jordan", None, 0.8, ["sherlock"], None,
                attributes={"name": ["Jordan Lee"], "emails": ["jordan@example.com"]},
            ))

    monkeypatch.setattr(engine, "plan_run", plan)
    monkeypatch.setattr(engine, "run_tools", run_tools)
    return seen


def _data(result):
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


@pytest.fixture
def directory(invoke):
    return _data(invoke("new", "Jordan Lee", "--json"))["dir"]


def test_new_and_list(invoke, tmp_path):
    assert _data(invoke("list", "--json")) == {"subjects": []}
    directory = _data(invoke("new", "Jordan Lee", "--json"))["dir"]
    assert Path(directory) == tmp_path / "home" / "cases" / "jordan-lee"
    items = _data(invoke("list", "--json"))["subjects"]
    assert len(items) == 1
    assert {key: items[0][key] for key in ("dir", "label", "fact_count", "finding_count")} == {
        "dir": directory, "label": "Jordan Lee", "fact_count": 0, "finding_count": 0,
    }
    assert directory in invoke("list").stdout
    assert invoke("new", "Jordan Lee").stdout.strip() == directory + "-2"


def test_add_fact_show_and_remove(invoke, directory, runs):
    name = _data(invoke("add-fact", directory, "name", "Jordan Lee", "--no-run", "--json"))
    assert name["run"] is None
    username = _data(invoke("add-fact", directory, "username", "jordan", "--json"))
    assert username["run"]["fact_id"] == username["fact"]["id"]
    assert runs == [("username", False, None)]

    shown = _data(invoke("show", directory, "--json"))
    assert shown["facts"] == [name["fact"], username["fact"]]
    assert shown["runs"] == [username["run"]]
    finding, = shown["findings"]
    assert finding["level"] == "possible"
    assert finding["reasons"] == ["name matches"]
    assert finding["evidence"] == [name["fact"]["id"]]
    assert finding["verdict"] == "unreviewed"
    assert shown["leads"][0]["value"] == "jordan@example.com"
    assert "name matches" in invoke("show", directory).stdout

    fact_id = name["fact"]["id"]
    assert _data(invoke("remove-fact", directory, fact_id, "--json")) == {"removed_fact_id": fact_id}
    after = _data(invoke("show", directory, "--json"))
    assert after["facts"] == [username["fact"]]
    assert after["findings"][0]["reasons"] == ["only shares the username"]


def test_verdict_and_leads(invoke, directory, runs):
    _data(invoke("add-fact", directory, "username", "jordan", "--json"))
    lead, = _data(invoke("leads", directory, "--json"))["leads"]
    assert lead["kind"] == "email"
    assert lead["from_level"] == "unverified"
    assert runs == [("username", False, None)]
    for value in ("confirmed", "rejected", "unreviewed"):
        assert _data(invoke("verdict", directory, lead["from_finding"], value, "--json")) == {
            "finding_id": lead["from_finding"], "verdict": value,
        }
        assert _data(invoke("show", directory, "--json"))["findings"][0]["verdict"] == value
        assert _data(invoke("leads", directory, "--json")) == {"leads": [] if value == "rejected" else [lead]}
        if value == "rejected":
            refused = invoke("add-lead", directory, lead["kind"], lead["value"], "--json")
            assert refused.exit_code == 1
            assert "Lead not found" in json.loads(refused.stdout)["error"]
    assert runs == [("username", False, None)]

    added = _data(invoke("add-lead", directory, lead["kind"], lead["value"], "--json"))
    assert (added["fact"]["source"], added["fact"]["from_finding"]) == ("lead", lead["from_finding"])
    assert added["run"]["fact_id"] == added["fact"]["id"]
    assert _data(invoke("leads", directory, "--json")) == {"leads": []}
    assert runs == [("username", False, None), ("email", False, None)]


def test_active_and_proxy_follow_saved_settings(invoke, directory, runs):
    result = invoke("active", directory, "on", "--json")
    assert _data(result) == {"active": True}
    assert result.stderr.strip() == engine.ACTIVE_WARNING
    assert runs == []
    proxy = "socks5://127.0.0.1:9050"
    assert CliRunner().invoke(cli.app, ["config", "set", "proxy", proxy]).exit_code == 0
    _data(invoke("add-fact", directory, "username", "jordan", "--json"))
    assert _data(invoke("active", directory, "off", "--json")) == {"active": False}
    _data(invoke("add-fact", directory, "username", "other", "--json"))
    assert runs == [("username", True, proxy), ("username", False, proxy)]


def test_report_rewrites_all_formats_and_show_includes_infrastructure(invoke, directory):
    folder = Path(directory)
    (folder / "report.json").write_text("stale", encoding="utf-8")
    finding = Finding("subdomain", "www.example.com", None, 0.8, ["subfinder"], None)
    update_subject(folder, lambda subject: subject.findings.append(finding))
    original = (folder / "subject.json").stat().st_mtime_ns
    result = _data(invoke("report", directory, "--json"))
    assert result["paths"] == {fmt: str(folder / f"report.{fmt}") for fmt in ("json", "html", "md")}
    assert all(Path(path).is_file() for path in result["paths"].values())
    assert (folder / "subject.json").stat().st_mtime_ns == original
    report = json.loads((folder / "report.json").read_bytes())
    assert report["id"] == load_subject(folder).id
    assert report["credits"]
    shown, = _data(invoke("show", directory, "--json"))["findings"]
    assert (shown["level"], shown["reasons"], shown["verdict"]) == (None, [], "unreviewed")


@pytest.mark.parametrize(("args", "message"), [
    (("new", " "), "Enter a subject label"),
    (("show", "missing"), "No subject at"),
    (("remove-fact", "@", "missing"), "Unknown fact"),
    (("verdict", "@", "missing", "confirmed"), "unknown finding"),
    (("verdict", "@", "missing", "likely"), "unknown verdict"),
    (("active", "@", "maybe"), "Choose on or off"),
    (("add-fact", "@", "no-such-type", "value"), "unknown"),
    (("add-lead", "@", "email", "jordan@example.com"), "Lead not found"),
    (("report", "missing"), "No subject at"),
])
def test_action_errors_are_json(invoke, directory, args, message):
    result = invoke(*(directory if arg == "@" else arg for arg in args), "--json")
    assert result.exit_code == 1, result.output
    assert result.stderr == ""
    assert message in json.loads(result.stdout)["error"]


@pytest.mark.parametrize("args", [("new",), ("list", "--bad-option"), ("show", "foo", "bar")])
def test_usage_errors_are_json(invoke, args):
    result = invoke(*args, "--json")
    assert result.exit_code == 2, result.output
    assert set(json.loads(result.stdout)) == {"error"}


def test_agent_guide_commands_are_in_help(invoke):
    guide = (Path(__file__).resolve().parents[1] / "AGENTS.md").read_text(encoding="utf-8")
    commands = re.findall(r"^sn00p subject ([a-z-]+)\b.* --json$", guide, re.MULTILINE)
    assert len(set(commands)) == 11
    root_help = CliRunner().invoke(cli.app, ["--help"], terminal_width=120)
    assert root_help.exit_code == 0 and re.search(r"\bsubject\b", re.sub(r"\x1b\[[0-9;]*m", "", root_help.stdout))
    subject_help = invoke("--help")
    assert subject_help.exit_code == 0
    # CI forces colour, so strip ANSI codes before matching words.
    plain = re.sub(r"\x1b\[[0-9;]*m", "", subject_help.stdout)
    for command in commands:
        assert re.search(rf"\b{command}\b", plain)
        help_result = invoke(command, "--help")
        assert help_result.exit_code == 0 and "--json" in re.sub(r"\x1b\[[0-9;]*m", "", help_result.stdout)


@pytest.mark.parametrize("answer", ["\n", "y\n"])
def test_delete_prompt(directory, runs, invoke, monkeypatch, tmp_path, answer):
    _data(invoke("add-fact", directory, "username", "jordan", "--json"))
    os_trash = tmp_path / "trash"
    monkeypatch.setattr(store, "send2trash", lambda folder: folder.rename(os_trash))
    result = CliRunner().invoke(cli.app, ["subject", "delete", directory], input=answer)
    assert result.exit_code == 0, result.output
    assert 'Delete "Jordan Lee"? It has 1 fact, 1 finding and 1 run. It goes to the trash. [y/N]' in result.stdout
    assert Path(directory).exists() == (answer == "\n")
    assert os_trash.exists() == (answer == "y\n")


def test_delete_json_requires_yes(directory, invoke, monkeypatch, tmp_path):
    os_trash = tmp_path / "trash"
    monkeypatch.setattr(store, "send2trash", lambda folder: folder.rename(os_trash))
    refused = invoke("delete", directory, "--json")
    assert refused.exit_code == 1
    assert json.loads(refused.stdout) == {"error": "Pass --yes to confirm deletion with --json."}
    assert Path(directory).is_dir()

    assert _data(invoke("delete", directory, "--yes", "--json")) == {"deleted": directory, "method": "trash"}
    assert (os_trash / "subject.json").is_file()


def test_delete_cli_permanent_fallback(directory, invoke, monkeypatch):
    def no_trash(_):
        raise OSError("Trash unavailable")

    monkeypatch.setattr(store, "send2trash", no_trash)
    result = invoke("delete", directory, "--yes", "--json")
    assert result.exit_code == 1
    assert json.loads(result.stdout) == {
        "error": "Could not move this subject to the trash. Use --permanent to delete it for good.",
    }
    assert Path(directory).is_dir()
    assert _data(invoke("delete", directory, "--yes", "--permanent", "--json")) == {
        "deleted": directory, "method": "deleted",
    }
    assert not Path(directory).exists()
