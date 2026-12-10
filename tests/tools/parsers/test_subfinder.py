from pathlib import Path

import pytest

from trawl.models import Target, finding_id
from trawl.proxy import ProxySettings, apply_proxy
from trawl.tools.manifest import load_manifests

FIXTURE = Path(__file__).parents[2] / "fixtures" / "subfinder" / "stdout.jsonl"


def _parse(tmp_path, output, domain="example.com"):
    from trawl.tools.parsers import ParseContext, parse

    stdout = tmp_path / "stdout.txt"
    if output is not None:
        stdout.write_bytes(output)
    target = Target("domain", domain, domain)
    return parse("subfinder", ParseContext(target, stdout, tmp_path / "stderr.txt", tmp_path, 0))


def test_subfinder_parses_fixture(tmp_path):
    findings = _parse(tmp_path, FIXTURE.read_bytes()).findings

    assert len(findings) == 16
    assert all(f.kind == "subdomain" and f.sources == ["subfinder"] for f in findings)
    first = findings[0]
    assert (first.value, first.url, first.attributes) == (
        "qwewowgo3.example.com", "https://qwewowgo3.example.com", {"sources": ["anubis"]},
    )
    assert first.id == finding_id("subdomain", "qwewowgo3.example.com")
    assert Path(first.raw_ref) == tmp_path / "stdout.txt"
    by_value = {f.value: f for f in findings}
    assert by_value["mail.host.example.com"].attributes == {"sources": ["crtname"]}
    assert by_value["www.example.com"].attributes == {"sources": ["scanmalware"]}


def test_subfinder_merges_sources_and_reads_cs_lists(tmp_path):
    output = b"\n".join([
        b'{"host":"WWW.example.com","input":"example.com","sources":["crtsh","anubis"]}',
        b'{"host":"www.example.com","input":"example.com","source":"alienvault"}',
        b'{"host":"other.org","input":"example.com","source":"crtsh"}',
    ])
    findings = _parse(tmp_path, output).findings

    assert [(f.value, f.attributes) for f in findings] == [
        ("www.example.com", {"sources": ["crtsh", "anubis", "alienvault"]}),
    ]


@pytest.mark.parametrize("output", [None, b"", b"\r\n\r\n"])
def test_subfinder_empty_output_no_crash(tmp_path, output):
    assert _parse(tmp_path, output).findings == []


def test_subfinder_malformed_lines_are_skipped(tmp_path):
    output = (
        b'[INF] Loading provider config\n'
        b'{"host":"a.example.com","input":"example.com","source":"crtsh"}\n'
        b'{"host":"b.exam\n'
        b'["not", "an", "object"]\n'
        b'{"host": 5}\n'
        b'\n\xe2\x80\xa6[truncated by trawl]\n'
    )
    assert [f.value for f in _parse(tmp_path, output).findings] == ["a.example.com"]


def test_subfinder_manifest_valid():
    from trawl.tools.parsers import REGISTRY

    manifest = load_manifests()["subfinder"]
    assert manifest.parser in REGISTRY
    assert (manifest.author, manifest.license) == ("ProjectDiscovery", "MIT")
    assert manifest.repo == "https://github.com/projectdiscovery/subfinder"
    assert manifest.command[1:] == ["-d", "{value}", "-silent", "-nc", "-duc", "-oJ"]
    assert [mode.name for mode in manifest.modes_for("domain", active=True)] == ["default"]
    assert manifest.modes[0].opsec == "passive"
    assert set(manifest.install.assets) == {
        f"{os}-{arch}" for os in ("windows", "macos", "linux") for arch in ("x86_64", "arm64")
    }
    for key, asset in manifest.install.assets.items():
        assert asset.sha256 and len(asset.sha256) == 64, key
        assert asset.url.startswith("https://github.com/projectdiscovery/subfinder/releases/download/v2.17.0/")
        assert asset.archive == "zip"
        assert asset.exe_path == ("subfinder.exe" if key.startswith("windows") else "subfinder")
    proxied = apply_proxy(manifest, [], {}, ProxySettings("socks5://127.0.0.1:9050"))
    assert proxied is not None and proxied[0] == ["-proxy", "socks5://127.0.0.1:9050"]
