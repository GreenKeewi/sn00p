import json
from pathlib import Path

import pytest

from trawl.models import Target, finding_id
from trawl.proxy import ProxySettings, apply_proxy
from trawl.tools.manifest import load_manifests

FIXTURE = Path(__file__).parents[2] / "fixtures" / "dnstwist" / "stdout.json"


def _parse(tmp_path, output, domain="example.com"):
    from trawl.tools.parsers import ParseContext, parse

    stdout = tmp_path / "stdout.txt"
    if output is not None:
        stdout.write_bytes(output)
    target = Target("domain", domain, domain)
    return parse("dnstwist", ParseContext(target, stdout, tmp_path / "stderr.txt", tmp_path, 0))


def test_dnstwist_parses_fixture(tmp_path):
    findings = _parse(tmp_path, FIXTURE.read_bytes()).findings

    assert len(findings) == 12
    assert "example.com" not in {f.value for f in findings}
    assert all(f.kind == "lookalike_domain" and f.sources == ["dnstwist"] for f in findings)
    first = findings[0]
    assert (first.value, first.url, first.attributes) == (
        "exampler.com", "https://exampler.com", {"fuzzer": ["addition"], "ips": ["103.168.172.37"]},
    )
    assert first.id == finding_id("lookalike_domain", "exampler.com")
    assert Path(first.raw_ref) == tmp_path / "stdout.txt"
    by_value = {f.value: f for f in findings}
    assert by_value["xn--80ajb1au1a38g.com"].attributes == {"fuzzer": ["cyrillic"], "ips": ["185.199.109.153"]}
    assert by_value["exapmle.com"].attributes["fuzzer"] == ["transposition"]


def test_dnstwist_full_record_attributes(tmp_path):
    output = json.dumps([
        {"fuzzer": "*original", "domain": "example.com", "dns_a": ["93.184.215.14"]},
        {
            "fuzzer": "homoglyph", "domain": "Examp1e.com",
            "dns_a": ["192.0.2.1"], "dns_aaaa": ["2001:db8::1"], "dns_mx": ["mx.examp1e.com", "!ServFail"],
            "dns_ns": ["ns1.examp1e.com"], "whois_created": "2020-01-02", "whois_registrar": "Example Registrar",
            "geoip": "US",
        },
    ]).encode()
    [finding] = _parse(tmp_path, output).findings

    assert finding.value == "examp1e.com"
    assert finding.attributes == {
        "fuzzer": ["homoglyph"], "ips": ["192.0.2.1", "2001:db8::1"], "mx": ["mx.examp1e.com"],
        "ns": ["ns1.examp1e.com"], "created": ["2020-01-02"], "registrar": ["Example Registrar"],
    }


@pytest.mark.parametrize("output", [
    None, b"", b"\n", b"[]",
    b'[{"fuzzer": "*original", "domain": "example.com", "dns_a": ["93.184.215.14"]}]',
])
def test_dnstwist_empty_output_no_crash(tmp_path, output):
    assert _parse(tmp_path, output).findings == []


def test_dnstwist_malformed_output(tmp_path):
    with pytest.raises(ValueError):
        _parse(tmp_path, b'[{"fuzzer": "addition", "domain": "exam')
    with pytest.raises(ValueError):
        _parse(tmp_path, b'{"domain": "examplr.com"}')
    rows = b'[null, 5, {"fuzzer": "addition"}, {"fuzzer": "x", "domain": "not a domain"}]'
    assert _parse(tmp_path, rows).findings == []


def test_dnstwist_manifest_valid():
    from trawl.tools.parsers import REGISTRY

    manifest = load_manifests()["dnstwist"]
    assert manifest.parser in REGISTRY
    assert (manifest.author, manifest.license) == ("Marcin Ulikowski", "Apache-2.0")
    assert manifest.repo == "https://github.com/elceef/dnstwist"
    assert manifest.install.package == "dnstwist" and manifest.version == "20250130"
    passive = manifest.modes_for("domain", active=False)
    assert [mode.name for mode in passive] == ["default"]
    assert {"--registered", "--format", "json"} <= set(manifest.command)
    assert not {"-b", "--banners", "--lsh", "--phash", "-m", "--mxcheck"} & {*manifest.command, *passive[0].args}
    assert [mode.name for mode in manifest.modes_for("domain", active=True)] == ["default", "banners"]
    assert apply_proxy(manifest, [], {}, ProxySettings("http://127.0.0.1:8080")) is None
