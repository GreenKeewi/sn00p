import os
import time

import httpx
import pytest
import respx
from typer.testing import CliRunner

from sn00p import cli, updates
from sn00p.config import Config, update_setting


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SN00P_HOME", str(tmp_path))
    monkeypatch.setattr(updates, "__version__", "0.1.0")
    return tmp_path


@respx.mock
def test_latest_release_reads_github_tag_through_explicit_proxy():
    route = respx.get(updates._RELEASE_API).respond(json={"tag_name": "v0.2.0"})
    assert updates.latest_release("http://localhost:8080") == "v0.2.0"
    request = route.calls.last.request
    assert request.headers["Accept"] == "application/vnd.github+json"
    assert "Authorization" not in request.headers
    assert set(request.extensions["timeout"].values()) == {3.0}


@respx.mock
@pytest.mark.parametrize("response", [
    httpx.Response(404),
    httpx.Response(429),
    httpx.Response(200, text="not JSON"),
    httpx.Response(200, json={}),
    httpx.Response(200, json={"tag_name": 2}),
    httpx.Response(200, json={"tag_name": "main"}),
])
def test_missing_or_invalid_release_returns_none(response):
    respx.get(updates._RELEASE_API).mock(return_value=response)
    assert updates.latest_release(None) is None


@respx.mock
def test_proxy_failure_is_never_retried_direct():
    route = respx.get(updates._RELEASE_API).mock(side_effect=httpx.ProxyError("proxy unavailable"))
    assert updates.latest_release("socks5://localhost:9050") is None
    assert route.call_count == 1


@respx.mock
def test_notice_is_cached_for_24_hours_then_refreshed(home):
    route = respx.get(updates._RELEASE_API).respond(json={"tag_name": "v0.2.0"})
    notice = "sn00p 0.2.0 is out · run sn00p update"
    assert updates.cached_notice() == notice
    assert updates.cached_notice() == notice
    assert route.call_count == 1
    cache = home / "update-check.json"
    old = time.time() - updates._CHECK_INTERVAL - 1
    os.utime(cache, (old, old))
    route.respond(json={"tag_name": "v0.3.0"})
    assert updates.cached_notice() == "sn00p 0.3.0 is out · run sn00p update"
    assert route.call_count == 2


@respx.mock
def test_offline_failure_is_cached():
    route = respx.get(updates._RELEASE_API).mock(side_effect=httpx.ConnectError("offline"))
    assert updates.cached_notice() is None
    assert updates.cached_notice() is None
    assert route.call_count == 1


@respx.mock
@pytest.mark.parametrize("tag", ["v0.0.9", "v0.1.0"])
def test_current_or_newer_install_has_no_notice(tag):
    respx.get(updates._RELEASE_API).respond(json={"tag_name": tag})
    assert updates.cached_notice() is None


@respx.mock
def test_notice_is_disabled_by_config_and_proxy(monkeypatch):
    route = respx.get(updates._RELEASE_API).respond(json={"tag_name": "v0.2.0"})
    monkeypatch.setattr(cli, "api_key_names", lambda: [])
    runner = CliRunner()
    assert runner.invoke(cli.app, ["config", "set", "update_check", "off"]).exit_code == 0
    assert "update_check = off" in runner.invoke(cli.app, ["config", "get"]).stdout
    assert updates.cached_notice() is None
    assert runner.invoke(cli.app, ["config", "set", "update_check", "false"]).exit_code != 0
    assert runner.invoke(cli.app, ["config", "unset", "update_check"]).exit_code == 0
    assert Config.load().update_check
    update_setting("proxy", "http://localhost:8080")
    assert updates.cached_notice() is None
    assert route.call_count == 0
    update_setting("proxy", None)
    assert updates.cached_notice()
    assert route.call_count == 1
