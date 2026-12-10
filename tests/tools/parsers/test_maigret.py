import json
from pathlib import Path

import pytest

from sn00p.models import Target, finding_id
from sn00p.tools.manifest import load_manifests

FIXTURE = Path(__file__).parents[2] / "fixtures" / "maigret" / "report_torvalds_ndjson.json"
REPORT = "report_torvalds_ndjson.json"


def _parse(tmp_path, data, name=REPORT):
    from sn00p.tools.parsers import ParseContext, parse

    if data is not None:
        (tmp_path / name).write_bytes(data)
    target = Target("username", "torvalds", "torvalds")
    return parse("maigret", ParseContext(target, tmp_path / "stdout.txt", tmp_path / "stderr.txt", tmp_path, 0))


def _record(url="https://example.test/torvalds", ids=None, **extra):
    record = {
        "sitename": "Example",
        "username": "torvalds",
        "url_user": url,
        "is_similar": False,
        "status": {"username": "torvalds", "site_name": "Example", "url": url, "status": "Claimed",
                   "ids": ids or {}},
    }
    record.update(extra)
    return json.dumps(record)


def test_maigret_parses_fixture(tmp_path):
    findings = _parse(tmp_path, FIXTURE.read_bytes()).findings

    assert len(findings) == 4
    by_url = {finding.url: finding for finding in findings}
    github = by_url["https://github.com/torvalds"]
    assert (github.kind, github.value) == ("account", "https://github.com/torvalds")
    assert github.id == finding_id("account", "https://github.com/torvalds")
    assert github.sources == ["maigret"]
    assert github.confidence == 0.5
    assert github.seed_facts == []
    assert Path(github.raw_ref) == tmp_path / REPORT
    assert github.attributes == {
        "site": ["GitHub"],
        "name": ["Linus Torvalds"],
        "location": ["Portland, OR"],
        "created": ["2011-09-03T15:26:22Z"],
        "image": ["https://avatars.githubusercontent.com/u/1024025?v=4"],
    }
    tumblr = by_url["https://www.tumblr.com/torvalds"]
    assert (tumblr.kind, tumblr.attributes) == ("account", {"site": ["Tumblr"]})
    assert "https://gist.github.com/torvalds" in by_url


def test_maigret_maps_profile_fields_to_attributes(tmp_path):
    ids = {
        "fullname": "Linus Torvalds", "name": "", "city": "Portland", "country": "US",
        "about": "Just a kernel hacker", "links": "['https://kernel.org', '']",
        "website": "https://example.test/home", "email": "linus@example.test",
        "gravatar_email_md5_hash": "abc", "created_at": "2011-09-03", "avatar": "https://example.test/a.png",
        "follower_count": "10", "is_verified": "None",
    }
    record = _record(ids=ids, ids_links=["https://kernel.org"],
                     ids_usernames={"torvalds": "username", "linus": "username", "1024025": "gaia_id"})
    [finding] = _parse(tmp_path, record.encode()).findings

    assert finding.attributes == {
        "site": ["Example"],
        "name": ["Linus Torvalds"],
        "location": ["US", "Portland"],
        "bio": ["Just a kernel hacker"],
        "emails": ["linus@example.test"],
        "created": ["2011-09-03"],
        "image": ["https://example.test/a.png"],
        "urls": ["https://kernel.org", "https://example.test/home"],
        "usernames": ["linus"],
    }


def test_maigret_skips_unclaimed_and_non_web_urls_and_marks_similar(tmp_path):
    lines = [
        _record("https://a.test/torvalds"),
        _record("https://a.test/torvalds/"),
        _record("javascript:alert(1)"),
        json.dumps({"sitename": "B", "status": {"status": "Available", "url": "https://b.test/x"}}),
        _record("https://c.test/search?q=torvalds", is_similar=True),
        "",
    ]
    findings = _parse(tmp_path, "\n".join(lines).encode()).findings

    assert [(f.url, f.confidence) for f in findings] == [
        ("https://a.test/torvalds", 0.5), ("https://c.test/search?q=torvalds", 0.25),
    ]


@pytest.mark.parametrize("data", [None, b"", b"\n\n"])
def test_maigret_empty_output_no_crash(tmp_path, data):
    assert _parse(tmp_path, data).findings == []


def test_maigret_skips_malformed_lines(tmp_path):
    data = FIXTURE.read_bytes() + b'{"sitename": "Trunc'
    assert len(_parse(tmp_path, b'[1, 2]\n' + data).findings) == 4


def test_maigret_malformed_output_surfaces_parser_error(tmp_path):
    with pytest.raises(ValueError, match="not a Maigret ndjson report"):
        _parse(tmp_path, b"\x00\xff garbage\n{not json")


def test_maigret_manifest_valid():
    manifest = load_manifests()["maigret"]
    from sn00p.tools.parsers import REGISTRY

    assert manifest.parser in REGISTRY
    assert manifest.author == "Soxoj"
    assert manifest.license == "MIT"
    assert manifest.repo == "https://github.com/soxoj/maigret"
    assert manifest.install.package == "maigret"
    assert manifest.version == "0.6.7"
    assert manifest.proxy == "none"
    assert [mode.name for mode in manifest.modes_for("username", active=False)] == ["default"]
    assert all(mode.opsec == "passive" for mode in manifest.modes)
    assert "--no-recursion" in manifest.command
    assert manifest.command[-2:] == ["--", "{value}"]
