from pathlib import Path

import pytest

from sn00p.models import Target, finding_id
from sn00p.tools.manifest import load_manifests

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sherlock" / "torvalds.csv"
HEADER = b"username,name,url_main,url_user,exists,http_status,response_time_s\r\n"


def _parse(tmp_path, csv_bytes, name="torvalds.csv"):
    from sn00p.tools.parsers import ParseContext, parse

    if csv_bytes is not None:
        (tmp_path / name).write_bytes(csv_bytes)
    target = Target("username", "torvalds", "torvalds")
    return parse("sherlock", ParseContext(target, tmp_path / "stdout.txt", tmp_path / "stderr.txt", tmp_path, 0))


def test_sherlock_parses_fixture(tmp_path):
    findings = _parse(tmp_path, FIXTURE.read_bytes()).findings

    assert len(findings) == 6
    by_url = {finding.url: finding for finding in findings}
    github = by_url["https://www.github.com/torvalds"]
    assert (github.kind, github.value) == ("account", "https://www.github.com/torvalds")
    assert github.id == finding_id("account", "https://www.github.com/torvalds")
    assert github.sources == ["sherlock"]
    assert github.confidence == 0.5
    assert github.attributes == {"site": ["GitHub"]}
    assert github.seed_facts == []
    assert Path(github.raw_ref) == tmp_path / "torvalds.csv"
    hn = by_url["https://news.ycombinator.com/user?id=torvalds"]
    assert (hn.kind, hn.attributes) == ("account", {"site": ["HackerNews"]})
    assert "https://hub.docker.com/u/torvalds/" in by_url


@pytest.mark.parametrize("csv_bytes", [None, b"", b"\r\n", HEADER])
def test_sherlock_empty_output_no_crash(tmp_path, csv_bytes):
    assert _parse(tmp_path, csv_bytes).findings == []


def test_sherlock_keeps_only_claimed_rows_with_web_urls(tmp_path):
    rows = HEADER + (
        b"torvalds,GitHub,https://www.github.com/,https://www.github.com/torvalds,Claimed,200,1.0\r\n"
        b"torvalds,Reddit,https://www.reddit.com/,https://www.reddit.com/user/torvalds,Unknown,?,\r\n"
        b"torvalds,Nope,https://nope.example/,https://nope.example/torvalds,Available,404,1.0\r\n"
        b"torvalds,Odd,https://odd.example/,javascript:alert(1),Claimed,200,1.0\r\n"
        b"torvalds,Short\r\n"
        b"torvalds,GitHub,https://www.github.com/,https://www.github.com/torvalds/,Claimed,200,1.0\r\n"
    )
    findings = _parse(tmp_path, rows).findings

    assert [finding.url for finding in findings] == ["https://www.github.com/torvalds"]


def test_sherlock_reads_every_expanded_username_csv(tmp_path):
    (tmp_path / "tor_valds.csv").write_bytes(
        HEADER + b"tor_valds,GitLab,https://gitlab.com/,https://gitlab.com/tor_valds,Claimed,200,1.0\r\n"
    )
    findings = _parse(tmp_path, FIXTURE.read_bytes()).findings

    assert len(findings) == 7
    assert "https://gitlab.com/tor_valds" in {finding.url for finding in findings}


def test_sherlock_malformed_output_surfaces_parser_error(tmp_path):
    with pytest.raises(ValueError, match="not a Sherlock CSV"):
        _parse(tmp_path, b"\x00\xffnot,a,sherlock\r\ncsv file at all\r\n")


def test_sherlock_manifest_valid():
    manifest = load_manifests()["sherlock"]
    from sn00p.tools.parsers import REGISTRY

    assert manifest.parser in REGISTRY
    assert manifest.author and manifest.license == "MIT"
    assert manifest.repo == "https://github.com/sherlock-project/sherlock"
    assert manifest.install.package == "sherlock-project"
    assert manifest.version == "0.16.2"
    assert manifest.proxy == "env"
    assert [mode.name for mode in manifest.modes_for("username", active=False)] == ["default"]
    assert all(mode.opsec == "passive" for mode in manifest.modes)
    assert manifest.command[-2:] == ["--", "{value}"]
