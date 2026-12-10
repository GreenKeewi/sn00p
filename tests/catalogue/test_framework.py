import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from trawl.catalogue.framework import FRAMEWORK_URL, load_framework
from trawl.paths import cache_dir

FIXTURE = Path(__file__).parents[1] / "fixtures" / "arf.small.json"


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path):
    monkeypatch.setenv("TRAWL_HOME", str(tmp_path))


def test_parses_leaves_with_paths(respx_mock):
    respx_mock.get(FRAMEWORK_URL).respond(content=FIXTURE.read_bytes())

    result = load_framework()

    assert len(result.entries) == 20
    github = next(entry for entry in result.entries if entry.name == "GitHub")
    assert github.category_path == ("Username", "Username Search")
    assert github.registration is False
    assert github.api is True


def test_entries_without_metadata_keep_nones(respx_mock):
    respx_mock.get(FRAMEWORK_URL).respond(content=FIXTURE.read_bytes())

    result = load_framework()

    legacy = next(entry for entry in result.entries if entry.name == "Legacy User Search")
    assert legacy.description is legacy.status is legacy.pricing is legacy.opsec is None
    assert legacy.registration is legacy.api is legacy.local_install is legacy.deprecated is legacy.input is None


def test_uses_fresh_cache_without_network(respx_mock):
    cache = cache_dir()
    (cache / "arf.json").write_bytes(FIXTURE.read_bytes())
    (cache / "arf.meta.json").write_text(
        json.dumps({"fetched_at": datetime.now(timezone.utc).isoformat(), "etag": None}),
        encoding="utf-8",
    )

    result = load_framework()

    assert result.source == "cache"
    assert result.notice is None
    assert not respx_mock.calls


def test_refresh_fetches_and_writes_cache(respx_mock):
    response = respx_mock.get(FRAMEWORK_URL).respond(
        content=FIXTURE.read_bytes(), headers={"etag": '"v1"'}
    )

    with httpx.Client() as client:
        result = load_framework(refresh=True, client=client)

    assert response.called
    assert result.source == "network"
    assert (cache_dir() / "arf.json").read_bytes() == FIXTURE.read_bytes()
    metadata = json.loads((cache_dir() / "arf.meta.json").read_text(encoding="utf-8"))
    assert metadata["etag"] == '"v1"'
    assert datetime.fromisoformat(metadata["fetched_at"]) == result.fetched_at


def test_offline_falls_back_to_snapshot_with_notice(respx_mock):
    respx_mock.get(FRAMEWORK_URL).mock(side_effect=httpx.ConnectError("offline"))

    result = load_framework()

    assert result.source == "snapshot"
    assert result.entries
    assert "using offline snapshot from" in result.notice


def test_network_error_prefers_stale_cache(respx_mock):
    cache = cache_dir()
    (cache / "arf.json").write_bytes(FIXTURE.read_bytes())
    stale = datetime.now(timezone.utc) - timedelta(days=8)
    (cache / "arf.meta.json").write_text(
        json.dumps({"fetched_at": stale.isoformat(), "etag": '"old"'}), encoding="utf-8"
    )
    request = respx_mock.get(FRAMEWORK_URL).mock(side_effect=httpx.ConnectError("offline"))

    result = load_framework()

    assert request.calls.last.request.headers["if-none-match"] == '"old"'
    assert result.source == "cache"
    assert result.fetched_at == stale
    assert result.notice
