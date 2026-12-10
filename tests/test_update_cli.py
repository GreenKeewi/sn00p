import json
import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import respx
from typer.testing import CliRunner

from sn00p import cli, update_cli, updates
from sn00p.config import update_setting
from sn00p.tools.manifest import load_manifests


@pytest.fixture
def invoke(tmp_path, monkeypatch):
    monkeypatch.setenv("SN00P_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(updates, "__version__", "0.1.0")
    monkeypatch.setattr(update_cli, "__version__", "0.1.0")
    monkeypatch.setattr(update_cli, "_WINDOWS", False)
    monkeypatch.setattr(update_cli, "sys", SimpleNamespace(prefix=str(tmp_path / "sn00p")))
    return lambda *args: CliRunner().invoke(cli.app, ["update", *args])


@pytest.fixture
def drift(monkeypatch):
    manifests = load_manifests()
    sherlock = replace(manifests["sherlock"], version="0.16.2")
    monkeypatch.setattr(update_cli, "load_manifests", lambda: {**manifests, "sherlock": sherlock})
    monkeypatch.setattr(update_cli, "installed_version", lambda manifest: {
        "sherlock": "0.16.1", "maigret": manifests["maigret"].version,
    }.get(manifest.name))
    return sherlock


@respx.mock
def test_check_only_reports_release_and_installed_pins(invoke, drift, monkeypatch, tmp_path):
    route = respx.get(updates._RELEASE_API).respond(json={"tag_name": "v0.2.0"})
    monkeypatch.setattr(update_cli, "_apply_release", lambda *a, **k: pytest.fail("unexpected release install"))
    monkeypatch.setattr(update_cli, "_install_tools", lambda *a, **k: pytest.fail("unexpected tool install"))
    update_setting("update_check", "off")
    update_setting("proxy", "http://localhost:9090")
    result = invoke("--check", "--yes")
    assert result.exit_code == 0, result.output
    assert "sn00p 0.1.0 installed. Latest release is 0.2.0." in result.stdout
    assert "sherlock: installed 0.16.1, expected 0.16.2" in result.stdout
    assert "maigret" not in result.stdout
    assert route.call_count == 1
    assert not (tmp_path / "home" / "update-check.json").exists()


@respx.mock
def test_proxy_failure_is_clear_and_does_not_retry(invoke, drift):
    update_setting("proxy", "socks5://localhost:9050")
    route = respx.get(updates._RELEASE_API).mock(side_effect=httpx.ConnectError("offline"))
    result = invoke("--check")
    assert result.exit_code == 1, result.output
    assert "through the configured proxy" in result.stderr
    assert "sherlock: installed" in result.stdout
    assert route.call_count == 1


@respx.mock
def test_apply_skips_release_installation_when_proxy_is_set(invoke, monkeypatch, tmp_path):
    respx.get(updates._RELEASE_API).respond(json={"tag_name": "v0.2.0"})
    update_setting("proxy", "http://localhost:9090")
    _uv_receipt(tmp_path, monkeypatch)
    monkeypatch.setattr(update_cli, "_apply_release", lambda *a, **k: pytest.fail("unexpected release install"))
    result = invoke("--yes")
    assert result.exit_code == 1, result.output
    assert "skipped while a proxy is set" in result.stderr


@respx.mock
@pytest.mark.parametrize("tag", ["v0.1.0", "v0.2.0"])
def test_non_uv_install_prints_manual_command(invoke, tag):
    respx.get(updates._RELEASE_API).respond(json={"tag_name": tag})
    result = invoke()
    assert result.exit_code == 1, result.output
    assert result.stdout.strip() == f"uv tool install --force git+https://github.com/GreenKeewi/sn00p@{tag}"


def _uv_receipt(tmp_path, monkeypatch):
    prefix = tmp_path / "sn00p"
    prefix.mkdir()
    executable = prefix / "bin" / "python"
    entrypoint = tmp_path / "tool-bin" / "sn00p"
    (prefix / "uv-receipt.toml").write_text(
        "[tool]\nentrypoints = [{name = 'sn00p', install-path = " + json.dumps(entrypoint.as_posix()) + "}]\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(update_cli.sys, "executable", str(executable), raising=False)
    monkeypatch.setattr(update_cli, "find_uv_bin", lambda: str(prefix / "bin" / "uv"))
    return executable, entrypoint


@respx.mock
def test_update_uses_uv_and_reviews_pins_in_upgraded_python(invoke, monkeypatch, tmp_path):
    respx.get(updates._RELEASE_API).respond(json={"tag_name": "v0.2.0"})
    executable, entrypoint = _uv_receipt(tmp_path, monkeypatch)
    commands = []

    def run(args, *, env, check):
        assert check
        assert Path(env["UV_TOOL_DIR"]) == tmp_path
        assert Path(env["UV_TOOL_BIN_DIR"]) == entrypoint.parent
        commands.append(args)

    monkeypatch.setattr(update_cli.subprocess, "run", run)
    result = invoke("--yes")
    assert result.exit_code == 0, result.output
    assert commands == [
        [str(executable.with_name("uv")), "tool", "install", "--force",
         "git+https://github.com/GreenKeewi/sn00p@v0.2.0"],
        [str(executable), "-I", "-m", "sn00p.update_cli", "--yes"],
    ]


@respx.mock
def test_failed_release_install_does_not_review_old_pins(invoke, monkeypatch, tmp_path):
    respx.get(updates._RELEASE_API).respond(json={"tag_name": "v0.2.0"})
    _uv_receipt(tmp_path, monkeypatch)
    commands = []

    def run(args, **kwargs):
        commands.append(args)
        raise subprocess.CalledProcessError(2, args)

    monkeypatch.setattr(update_cli.subprocess, "run", run)
    result = invoke()
    assert result.exit_code == 1
    assert len(commands) == 1
    assert "Update failed (exit 2)" in result.stderr


@respx.mock
@pytest.mark.parametrize(("args", "interactive", "confirm", "reinstall"), [
    (["--yes"], False, None, True),
    ([], False, None, False),
    ([], True, False, False),
    ([], True, True, True),
])
def test_current_release_offers_only_changed_tool_pins(
    invoke, drift, monkeypatch, tmp_path, args, interactive, confirm, reinstall,
):
    respx.get(updates._RELEASE_API).respond(json={"tag_name": "v0.1.0"})
    _uv_receipt(tmp_path, monkeypatch)
    installed = []
    asked = []
    monkeypatch.setattr(update_cli, "_install_tools", installed.extend)
    monkeypatch.setattr(update_cli.typer, "get_text_stream", lambda _: SimpleNamespace(isatty=lambda: interactive))
    monkeypatch.setattr(update_cli.typer, "confirm", lambda *a, **kw: asked.append(1) or confirm)
    result = invoke(*args)
    assert result.exit_code == 0, result.output
    assert len(asked) == (confirm is not None)
    assert installed == ([drift] if reinstall else [])
    assert "sherlock: installed 0.16.1, expected 0.16.2" in result.stdout
