import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sn00p import cli
from sn00p.catalogue.framework import FRAMEWORK_URL
from sn00p.catalogue.overlay import OverlayEntry
from sn00p.paths import cache_dir

FIXTURE = Path(__file__).parent / "fixtures" / "arf.small.json"


@pytest.fixture
def fixture_launcher(monkeypatch, tmp_path, respx_mock):
    monkeypatch.setenv("SN00P_HOME", str(tmp_path))
    respx_mock.get(FRAMEWORK_URL).respond(content=FIXTURE.read_bytes())
    monkeypatch.setattr(cli, "load_overlay", lambda: [
        OverlayEntry(
            match_url=url,
            match_name=None,
            query_template={"username": f"{url}{{value}}"},
            extra=None,
            credit_author=None,
            credit_license=None,
        )
        for url in ("https://github.com/", "https://users.example.com/", "https://accounts.example.com/")
    ])
    return CliRunner()


def test_links_json_output(fixture_launcher):
    result = fixture_launcher.invoke(cli.app, ["links", "torvalds", "--json"])

    assert result.exit_code == 0, result.output
    links = json.loads(result.stdout)
    assert links and all(link["url"].startswith(("http://", "https://")) for link in links)
    assert links[0]["url"] == "https://github.com/torvalds"


def test_open_opens_only_filled(fixture_launcher, monkeypatch):
    opened = []
    monkeypatch.setattr(cli.webbrowser, "open", lambda url, new: opened.append((url, new)))

    result = fixture_launcher.invoke(cli.app, ["links", "torvalds", "--open", "3"])

    assert result.exit_code == 0, result.output
    assert len(opened) == 3
    assert all(url.endswith("/torvalds") and new == 2 for url, new in opened)


def test_links_table_preserves_paste_guidance(fixture_launcher):
    result = fixture_launcher.invoke(cli.app, ["links", "torvalds"])

    assert result.exit_code == 0, result.output
    assert "search there for: torvalds" in result.stdout


def test_links_table_caps_rows_per_category(monkeypatch, tmp_path):
    monkeypatch.setenv("SN00P_HOME", str(tmp_path))
    data = json.loads(FIXTURE.read_bytes())
    rows = data["children"][0]["children"][0]["children"]
    rows[:] = [dict(rows[0], name=f"Site {i:02d}") for i in range(17)]
    (cache_dir() / "arf.json").write_text(json.dumps(data), encoding="utf-8")
    (cache_dir() / "arf.meta.json").write_text(
        json.dumps({"fetched_at": datetime.now(timezone.utc).isoformat()}), encoding="utf-8"
    )
    monkeypatch.setattr(cli, "load_overlay", list)

    result = CliRunner().invoke(cli.app, ["links", "torvalds"])
    all_rows = CliRunner().invoke(cli.app, ["links", "torvalds", "--all"])

    assert result.exit_code == all_rows.exit_code == 0
    assert "+2 more (use --all)" in result.stdout
    assert "Site 16" in all_rows.stdout
