from pathlib import Path

import pytest

from sn00p.models import Target, finding_id
from sn00p.tools.manifest import load_manifests

FIXTURE = Path(__file__).parents[2] / "fixtures" / "exiftool" / "stdout.json"


def _parse_stdout(tmp_path, output):
    from sn00p.tools.parsers import ParseContext, parse

    stdout = tmp_path / "stdout.txt"
    if output is not None:
        stdout.write_bytes(output)
    target = Target("file", "p4 sample.png", "p4 sample.png")
    return parse("exiftool", ParseContext(target, stdout, tmp_path / "stderr.txt", tmp_path, 0))


def test_exiftool_parses_fixture(tmp_path):
    result = _parse_stdout(tmp_path, FIXTURE.read_bytes())

    assert len(result.findings) == 1
    finding = result.findings[0]
    assert (finding.kind, finding.value, finding.url) == ("metadata", "p4 sample.png", None)
    assert finding.id == finding_id("metadata", "p4 sample.png")
    assert finding.sources == ["exiftool"]
    assert Path(finding.raw_ref) == tmp_path / "stdout.txt"
    assert finding.seed_facts == []
    assert finding.attributes == {
        "name": ["Trawl Fixture Artist"],
        "location": ["43.5, -79.25"],
        "software": ["Trawl Fixture Generator"],
    }


@pytest.mark.parametrize("output", [None, b"", b" \r\n", b"[]", b'[{"ExifTool:Error":"File not found"}]'])
def test_exiftool_empty_output_no_crash(tmp_path, output):
    assert _parse_stdout(tmp_path, output).findings == []


def test_exiftool_preserves_xmp_creators_and_uses_gps_refs(tmp_path):
    result = _parse_stdout(tmp_path, b"""[{
        "EXIF:Artist": "Trawl Fixture Artist",
        "XMP:Creator": ["Trawl Fixture Artist", "Trawl Fixture Editor"],
        "XMP:CreatorTool": "Trawl Fixture Generator",
        "EXIF:GPSLatitude": 12.5,
        "EXIF:GPSLatitudeRef": "S",
        "EXIF:GPSLongitude": 3.25,
        "EXIF:GPSLongitudeRef": "E"
    }]""")

    assert result.findings[0].attributes == {
        "name": ["Trawl Fixture Artist", "Trawl Fixture Editor"],
        "location": ["-12.5, 3.25"],
        "software": ["Trawl Fixture Generator"],
    }


def test_exiftool_malformed_output_surfaces_parser_error(tmp_path):
    with pytest.raises(ValueError, match="Expecting value"):
        _parse_stdout(tmp_path, b"truncated JSON")


def test_exiftool_manifest_valid():
    manifest = load_manifests()["exiftool"]
    from sn00p.tools.parsers import REGISTRY

    assert manifest.parser in REGISTRY
    assert manifest.author == "Phil Harvey"
    assert manifest.license == "Artistic-1.0-Perl OR GPL-1.0-or-later"
    assert manifest.repo == "https://github.com/exiftool/exiftool"
    assert [mode.name for mode in manifest.modes_for("file", active=False)] == ["default"]
    assert manifest.modes_for("domain", active=True) == []
    assert manifest.output == "stdout_json"
