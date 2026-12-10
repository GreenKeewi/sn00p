from pathlib import Path

from trawl.tools.manifest import load_manifests

README = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")


def test_every_tool_is_credited_in_readme():
    for manifest in load_manifests().values():
        row = next((line for line in README.splitlines() if f"[{manifest.name}]({manifest.repo})" in line), None)
        assert row is not None, f"{manifest.name} missing from the README credits table"
        assert manifest.author in row and manifest.license in row and manifest.version in row, manifest.name


def test_catalogue_is_credited():
    assert "OSINT Framework" in README and "lockfale" in README
