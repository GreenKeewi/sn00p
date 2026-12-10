import importlib.util
import re
from pathlib import Path

from sn00p.tools.manifest import load_manifests

ROOT = Path(__file__).parents[1]


def _build(tmp_path):
    spec = importlib.util.spec_from_file_location("build_site", ROOT / "scripts" / "build_site.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.build(tmp_path)
    return {path.name: path.read_text(encoding="utf-8") for path in tmp_path.glob("*.html")}


def test_site_lists_and_credits_every_tool(tmp_path):
    pages = _build(tmp_path)
    for manifest in load_manifests().values():
        assert f'href="{manifest.repo}"' in pages["credits.html"], manifest.name
        assert manifest.author in pages["credits.html"] and manifest.license in pages["credits.html"]
        assert manifest.name in pages["index.html"] and manifest.version in pages["index.html"]
    assert "lockfale" in pages["credits.html"] and "OSINT-Framework" in pages["index.html"]


def test_site_has_no_broken_local_links_or_third_party_resources(tmp_path):
    pages = _build(tmp_path)
    for name, html in pages.items():
        for target in re.findall(r'(?:href|src)="(?![a-z]+:)([^"#]+)', html):
            assert (tmp_path / target).exists(), f"{name} links to missing {target}"
        assert "<script" not in html, name
        assert re.findall(r'<link[^>]*href="([^"]+)"', html) == ["style.css"], name
        assert not re.findall(r'src="https?://', html), name


def test_changelog_page_shows_current_version(tmp_path):
    from sn00p import __version__
    pages = _build(tmp_path)
    assert f'id="v{__version__}"' in pages["changelog.html"]
