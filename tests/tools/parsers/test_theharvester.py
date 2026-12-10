import json
from pathlib import Path

import pytest

from sn00p.models import Target, finding_id
from sn00p.tools.manifest import load_manifests
from sn00p.tools.parsers.theharvester import OUTPUT_FILE

FIXTURE = Path(__file__).parents[2] / "fixtures" / "theharvester" / "theharvester.json"


def _parse(tmp_path, output, domain="example.com"):
    from sn00p.tools.parsers import ParseContext, parse

    if output is not None:
        (tmp_path / OUTPUT_FILE).write_bytes(output)
    target = Target("domain", domain, domain)
    return parse("theharvester", ParseContext(target, tmp_path / "stdout.txt", tmp_path / "stderr.txt", tmp_path, 0))


def test_theharvester_parses_fixture(tmp_path):
    findings = _parse(tmp_path, FIXTURE.read_bytes()).findings

    assert len(findings) == 12
    by_value = {finding.value: finding for finding in findings}
    assert [f.value for f in findings if f.kind == "subdomain"] == [
        "0000.example.com", "1.example.com", "123.example.com",
        "api.example.com", "dev.example.com", "mail.example.com",
    ]
    one = by_value["1.example.com"]
    assert (one.kind, one.url, one.attributes) == (
        "subdomain", "https://1.example.com", {"ips": ["83.14.191.100"]},
    )
    assert one.id == finding_id("subdomain", "1.example.com")
    assert one.sources == ["theHarvester"]
    assert Path(one.raw_ref) == tmp_path / OUTPUT_FILE
    assert by_value["api.example.com"].attributes == {}
    ipv6 = by_value["2606:4700:10::ac42:93f3"]
    assert (ipv6.kind, ipv6.url, ipv6.attributes) == ("ip", None, {})
    assert sum(f.kind == "ip" for f in findings) == 6
    assert not any(f.kind == "email" for f in findings)  # example.com returned none
    assert "example.com" not in by_value  # the wildcard entry is the input domain itself


def test_theharvester_emails_and_resolved_hosts(tmp_path):
    output = {
        "emails": ["Info@Example.COM", "info@example.com", "not-an-email"],
        "hosts": ["WWW.Example.com:93.184.215.14,2606:2800:21f:cb07:6820:80da:af6b:8b2c", "www.example.com",
                  "other.org", "evilexample.com", "bad host.example.com"],
        "ips": ["93.184.215.14", "10.0.0.0/8", "nonsense"],
    }
    findings = _parse(tmp_path, json.dumps(output).encode()).findings

    assert [(f.kind, f.value, f.url) for f in findings] == [
        ("email", "info@example.com", None),
        ("subdomain", "www.example.com", "https://www.example.com"),
        ("ip", "93.184.215.14", None),
        ("ip", "10.0.0.0/8", None),
    ]
    assert findings[1].attributes == {"ips": ["93.184.215.14", "2606:2800:21f:cb07:6820:80da:af6b:8b2c"]}


@pytest.mark.parametrize("output", [None, b"", b"  \n", b'{"cmd": "-d example.com", "hosts": [], "shodan": []}'])
def test_theharvester_empty_output_no_crash(tmp_path, output):
    assert _parse(tmp_path, output).findings == []


@pytest.mark.parametrize("output", [b'{"hosts": ["a.example.com"', b"[]", b'{"hosts": "a.example.com"}'])
def test_theharvester_malformed_output_is_a_parser_error(tmp_path, output):
    # The runner turns a parser exception into a "parser error" status and keeps the raw file.
    with pytest.raises(ValueError):
        _parse(tmp_path, output)


def test_theharvester_manifest_valid():
    from sn00p.tools.parsers import REGISTRY

    manifest = load_manifests()["theHarvester"]
    assert manifest.parser in REGISTRY
    assert manifest.author and manifest.license == "GPL-2.0-only"
    assert manifest.repo == "https://github.com/laramies/theHarvester"
    assert manifest.install.package == "theHarvester @ git+https://github.com/laramies/theHarvester@4.11.1"
    assert manifest.install.python == "3.12"
    assert manifest.output == "file_json" and manifest.output_file == OUTPUT_FILE
    assert manifest.proxy == "none"
    passive = manifest.modes_for("domain", active=False)
    assert [mode.name for mode in passive] == ["default"]
    sources = passive[0].args[passive[0].args.index("-b") + 1].split(",")
    assert "all" not in sources and "shodanInternetDB" not in sources and "duckduckgo" not in sources
    assert not any(flag in arg for arg in (*manifest.command, *passive[0].args) for flag in ("-c", "-r", "-t", "-n"))
    assert {mode.name for mode in manifest.modes_for("domain", active=True)} == {"dns-brute", "dns-resolve"}  # dns-resolve replaces default
