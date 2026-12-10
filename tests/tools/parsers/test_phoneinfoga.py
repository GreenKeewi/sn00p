from pathlib import Path

import pytest

from trawl.models import Target, finding_id
from trawl.tools.manifest import BinaryInstall, load_manifests

FIXTURE = Path(__file__).parents[2] / "fixtures" / "phoneinfoga" / "stdout.txt"
NUMBER = "+14155552671"


def _parse(tmp_path, output, exit_code=0):
    from trawl.tools.parsers import ParseContext, parse

    stdout = tmp_path / "stdout.txt"
    if output is not None:
        stdout.write_bytes(output)
    target = Target("phone", NUMBER, NUMBER)
    return parse("phoneinfoga", ParseContext(target, stdout, tmp_path / "stderr.txt", tmp_path, exit_code))


def test_phoneinfoga_parses_fixture(tmp_path):
    findings = _parse(tmp_path, FIXTURE.read_bytes()).findings

    assert len(findings) == 7
    info = findings[0]
    assert (info.kind, info.value, info.url) == ("phone_info", NUMBER, None)
    assert info.id == finding_id("phone_info", NUMBER)
    assert info.sources == ["phoneinfoga"]
    assert Path(info.raw_ref) == tmp_path / "stdout.txt"
    assert info.attributes == {"phones": [NUMBER, "(415) 555-2671"], "location": ["US"]}

    links = findings[1:]
    assert all(f.kind == "search_link" and f.url == f.value for f in links)
    assert links[0].value == (
        "https://www.google.com/search?q=site%3Afacebook.com+intext%3A%2214155552671%22"
        "+%7C+intext%3A%22%2B14155552671%22+%7C+intext%3A%224155552671%22"
    )
    assert links[0].attributes == {"category": ["Social media"]}
    assert links[2].value == "https://www.google.com/search?q=site%3Ahs3x.com+intext%3A%2214155552671%22"
    assert links[2].attributes == {"category": ["Disposable providers"]}
    assert [f.attributes["category"][0] for f in links] == [
        "Social media", "Social media", "Disposable providers", "Reputation", "Individuals", "General",
    ]


def test_phoneinfoga_keyed_scanners_errors_and_colour(tmp_path):
    # Shapes from lib/output/console.go and the numverify/ovh/googlecse result structs (v2.11.0),
    # with fatih/color escapes as on a TTY. Values are fictional.
    output = (
        "\x1b[97mRunning scan for phone number +33123456789...\n\n\x1b[0m"
        "\x1b[97mResults for googlecse\n\x1b[0m"
        "Results shown: \x1b[33m1\n\x1b[0m"
        "Total number of results: \x1b[33m1\n\x1b[0m"
        "Requests made: \x1b[33m1\n\x1b[0m"
        "\x1b[97mItems:\n\x1b[0m"
        "\tTitle: \x1b[33mFixture page\n\x1b[0m"
        "\tURL: \x1b[33mhttps://example.org/fixture\n\x1b[0m"
        "\n"
        "\x1b[97mResults for local\n\x1b[0m"
        "E164: \x1b[33m+33123456789\n\x1b[0m"
        "Country: \x1b[33mFR\n\x1b[0m"
        "Carrier: \x1b[33mFixture Mobile\n\x1b[0m"
        "\n"
        "\x1b[97mResults for numverify\n\x1b[0m"
        "Valid: \x1b[33mtrue\n\x1b[0m"
        "International format: \x1b[33m+33123456789\n\x1b[0m"
        "Local format: \x1b[33m0123456789\n\x1b[0m"
        "Country name: \x1b[33mFrance\n\x1b[0m"
        "Location: \x1b[33mParis\n\x1b[0m"
        "Carrier: \x1b[33mFixture Mobile\n\x1b[0m"
        "Line type: \x1b[33mmobile\n\x1b[0m"
        "\n"
        "\x1b[97mResults for ovh\n\x1b[0m"
        "Found: \x1b[33mtrue\n\x1b[0m"
        "City: \x1b[33mParis\n\x1b[0m"
        "\n"
        "The following scanners returned errors:\n"
        "googlesearch: URL: https://not-a-result.example\n"
        "\n"
        "4 scanner(s) succeeded\n"
    ).encode()
    findings = _parse(tmp_path, output).findings

    assert [f.kind for f in findings] == ["phone_info", "search_result"]
    assert findings[0].value == "+33123456789"
    assert findings[0].attributes == {
        "phones": ["+33123456789", "0123456789"],
        "location": ["FR", "France", "Paris"],
        "carrier": ["Fixture Mobile"],
        "line_type": ["mobile"],
    }
    assert findings[1].value == "https://example.org/fixture"
    assert findings[1].attributes == {"title": ["Fixture page"]}


@pytest.mark.parametrize("output", [
    None,
    b"",
    b"Running scan for phone number +1...\n",
    b"\x00\xff\xfe garbage: : :\n\tURL: https://x\n",
    b"Results for googlesearch\nSocial media:\n\tURL: javascript:alert(1)\n",
    b"Results for local\n\n0 scanner(s) succeeded\n",
])
def test_phoneinfoga_empty_or_malformed_output_no_crash(tmp_path, output):
    assert _parse(tmp_path, output).findings == []


def test_phoneinfoga_invalid_number_has_no_findings(tmp_path):
    # cmd/scan.go exitWithError writes to stderr and exits 1 after the banner line.
    output = b"Running scan for phone number 123...\n\n"
    assert _parse(tmp_path, output, exit_code=1).findings == []


def test_phoneinfoga_manifest_valid():
    from trawl.tools.parsers import REGISTRY

    manifest = load_manifests()["phoneinfoga"]
    assert manifest.parser in REGISTRY
    assert manifest.author == "sundowndev"
    assert manifest.license == "GPL-3.0"
    assert manifest.repo == "https://github.com/sundowndev/phoneinfoga"
    assert manifest.version == "2.11.0"
    assert manifest.maintained is False
    assert manifest.proxy == "env"
    assert manifest.command == ["{exe}", "scan", "-n", "{value}"]
    assert "serve" not in manifest.command
    assert [mode.name for mode in manifest.modes_for("phone", active=True)] == ["default"]
    assert manifest.modes_for("email", active=True) == []

    assert isinstance(manifest.install, BinaryInstall)
    assert set(manifest.install.assets) == {
        f"{system}-{arch}" for system in ("windows", "macos", "linux") for arch in ("x86_64", "arm64")
    }
    for key, asset in manifest.install.assets.items():
        assert asset.sha256 and len(asset.sha256) == 64
        assert "v2.11.0" in asset.url and asset.archive == "tar.gz"
        assert "armv" not in asset.url
        assert asset.exe_path == ("phoneinfoga.exe" if key.startswith("windows") else "phoneinfoga")
