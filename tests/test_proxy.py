from dataclasses import replace
from pathlib import Path

import pytest

from trawl.proxy import ProxySettings, apply_proxy, parse_proxy
from trawl.tools.manifest import load_manifests

PROXY = "socks5h://127.0.0.1:9050"


@pytest.fixture
def manifest(tmp_path):
    fixture = Path(__file__).parent / "fixtures" / "manifests" / "good.yaml"
    (tmp_path / fixture.name).write_bytes(fixture.read_bytes())
    return load_manifests(tmp_path)["Sample Utility"]


def test_none_proxy_tool_skipped_when_proxy_set(manifest):
    tool = replace(manifest, proxy="none", proxy_flag=None)

    assert apply_proxy(tool, ["sample"], {}, ProxySettings(PROXY)) is None


def test_none_proxy_tool_runs_without_proxy(manifest):
    tool = replace(manifest, proxy="none", proxy_flag=None)

    assert apply_proxy(tool, ["sample"], {"PATH": "bin"}, ProxySettings(None)) == (
        ["sample"], {"PATH": "bin"}
    )


def test_env_mode_sets_all_vars(manifest):
    tool = replace(manifest, proxy="env", proxy_flag=None)
    env = {"PATH": "bin", "NO_PROXY": "*", "no_proxy": "example.com"}

    argv, result = apply_proxy(tool, ["sample"], env, ProxySettings(PROXY))

    assert argv == ["sample"]
    assert result["PATH"] == "bin"
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        assert result[var] == PROXY
        assert result[var.lower()] == PROXY
    assert "NO_PROXY" not in result and "no_proxy" not in result
    assert env["NO_PROXY"] == "*"


def test_flag_mode_appends(manifest):
    argv = ["sample"]
    env = {"PATH": "bin"}

    assert apply_proxy(manifest, argv, env, ProxySettings(PROXY)) == (
        ["sample", "--proxy", PROXY], env
    )
    assert argv == ["sample"]


def test_flag_without_proxy_placeholder_fails_closed(manifest):
    tool = replace(manifest, proxy_flag=["--proxy", "other"])

    assert apply_proxy(tool, ["sample"], {}, ProxySettings(PROXY)) is None


def test_rejects_ftp_proxy():
    with pytest.raises(ValueError, match="proxy"):
        parse_proxy("ftp://127.0.0.1:9050")


@pytest.mark.parametrize("scheme", ["http", "https", "socks5", "socks5h"])
def test_proxy_schemes(scheme):
    url = f"{scheme}://127.0.0.1:9050"

    assert parse_proxy(url).url == url


def test_proxy_requires_valid_endpoint():
    with pytest.raises(ValueError, match="proxy"):
        parse_proxy("http://127.0.0.1:wrong")


def test_flag_proxy_goes_before_end_of_options_marker(manifest):
    tool = replace(manifest, proxy="flag", proxy_flag=["--proxy", "{proxy}"])
    argv, _ = apply_proxy(tool, ["tool", "--", "-weird-name"], {}, ProxySettings(PROXY))
    assert argv == ["tool", "--proxy", PROXY, "--", "-weird-name"]
