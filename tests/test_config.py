from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BrokenBarrierError

import httpx
import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError
from typer.testing import CliRunner

from trawl import cli
from trawl.catalogue import framework
from trawl.config import Config, api_key_names, get_api_key, set_api_key
from trawl.paths import data_dir


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        self.values = {}

    def get_password(self, service, username):
        return self.values.get((service, username))

    def set_password(self, service, username, password):
        self.values[(service, username)] = password

    def delete_password(self, service, username):
        try:
            del self.values[(service, username)]
        except KeyError as error:
            raise PasswordDeleteError(username) from error


@pytest.fixture(autouse=True)
def isolated_config(monkeypatch, tmp_path):
    monkeypatch.setenv("TRAWL_HOME", str(tmp_path))
    backend = MemoryKeyring()
    monkeypatch.setattr(keyring.core, "_keyring_backend", backend)
    return backend


def test_api_key_goes_to_keyring_not_toml(isolated_config):
    runner = CliRunner()
    assert runner.invoke(cli.app, ["config", "set", "concurrency", "3"]).exit_code == 0

    result = runner.invoke(cli.app, ["config", "set", "shodan_key", "abc123"])

    assert result.exit_code == 0, result.output
    assert isolated_config.values[("trawl", "shodan_key")] == "abc123"
    assert get_api_key("shodan_key") == "abc123"
    assert "shodan_key" not in (data_dir() / "config.toml").read_text(encoding="utf-8")
    assert "abc123" not in (data_dir() / "config.toml").read_text(encoding="utf-8")


def test_config_get_masks_keys():
    runner = CliRunner()
    assert runner.invoke(cli.app, ["config", "set", "shodan_key", "abc123"]).exit_code == 0
    assert runner.invoke(cli.app, ["config", "set", "short_key", "xyz"]).exit_code == 0

    result = runner.invoke(cli.app, ["config", "get"])

    assert result.exit_code == 0, result.output
    assert "shodan_key = ****c123" in result.stdout
    assert "short_key = ****" in result.stdout
    assert "abc123" not in result.stdout
    assert "xyz" not in result.stdout


def test_config_unset_removes_key():
    runner = CliRunner()
    assert runner.invoke(cli.app, ["config", "set", "sample_key", "abc123"]).exit_code == 0

    result = runner.invoke(cli.app, ["config", "unset", "sample_key"])

    assert result.exit_code == 0, result.output
    assert get_api_key("sample_key") is None
    assert "sample_key" not in runner.invoke(cli.app, ["config", "get"]).stdout


def test_concurrent_sets_keep_both_names(monkeypatch, isolated_config):
    barrier = Barrier(2)
    get_password = isolated_config.get_password

    def interleave_empty_index_reads(service, username):
        value = get_password(service, username)
        if service == "trawl.config" and value is None:
            try:
                barrier.wait(timeout=1)
            except BrokenBarrierError:
                pass
        return value

    monkeypatch.setattr(isolated_config, "get_password", interleave_empty_index_reads)
    names = ["first_key", "second_key"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda name: set_api_key(name, "dummy-value"), names))

    assert api_key_names() == names


def test_config_round_trips_and_unsets_settings(tmp_path):
    runner = CliRunner()
    cases = str(tmp_path / 'case reports "demo"')
    assert runner.invoke(cli.app, ["config", "set", "cases_dir", cases]).exit_code == 0
    assert runner.invoke(cli.app, ["config", "set", "concurrency", "7"]).exit_code == 0
    assert runner.invoke(cli.app, ["config", "set", "proxy", "http://127.0.0.1:8118"]).exit_code == 0

    config = Config.load()

    assert config.cases_dir == tmp_path / 'case reports "demo"'
    assert config.proxy == "http://127.0.0.1:8118"
    assert config.concurrency == 7
    assert runner.invoke(cli.app, ["config", "unset", "proxy"]).exit_code == 0
    assert runner.invoke(cli.app, ["config", "unset", "concurrency"]).exit_code == 0
    assert Config.load().proxy is None
    assert Config.load().concurrency == 4


def test_framework_uses_configured_proxy(monkeypatch):
    url = "http://127.0.0.1:8118"
    Config(proxy=url).save()
    client = httpx.Client
    proxy_args = []

    def create_client(*, proxy):
        proxy_args.append(proxy)
        return client(transport=httpx.MockTransport(lambda _: httpx.Response(503)))

    monkeypatch.setattr(framework.httpx, "Client", create_client)

    assert framework.load_framework().source == "snapshot"
    assert proxy_args == [url]
