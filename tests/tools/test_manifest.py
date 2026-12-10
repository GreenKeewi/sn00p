from pathlib import Path

import pytest

from trawl.tools.manifest import BinaryInstall, ManifestError, PythonInstall, load_manifests

FIXTURES = Path(__file__).parents[1] / "fixtures" / "manifests"


def _load_fixture(name, tmp_path):
    (tmp_path / name).write_bytes((FIXTURES / name).read_bytes())
    return load_manifests(tmp_path)


def test_loads_good_manifest(tmp_path):
    manifest = _load_fixture("good.yaml", tmp_path)["Sample Utility"]

    assert manifest.author == "Sample Project"
    assert manifest.license == "MIT"
    assert manifest.repo == "https://example.com/sample"
    assert manifest.version == "1.2.3"
    assert manifest.install == PythonInstall(package="sample==1.2.3", entrypoint="sample")
    assert manifest.parser == "sample_parser"
    assert manifest.timeout_s == 300
    assert manifest.proxy_flag == ["--proxy", "{proxy}"]


@pytest.mark.parametrize(("name", "reason"), [
    ("bad_credit.yaml", "author"),
    ("bad_proxy.yaml", "proxy_flag"),
    ("bad_mode_kind.yaml", "target_kinds"),
    ("bad_value.yaml", "value"),
    ("bad_output_file.yaml", "output_file"),
])
def test_rejects_bad_manifest(name, reason, tmp_path):
    with pytest.raises(ManifestError, match=reason) as error:
        _load_fixture(name, tmp_path)

    assert error.value.path == tmp_path / name
    assert reason in error.value.reason


@pytest.mark.parametrize(("kind", "active", "expected"), [
    ("domain", False, ["default"]),
    ("domain", True, ["default", "extended"]),
    ("username", True, ["default"]),
    ("email", True, []),
])
def test_modes_for(kind, active, expected, tmp_path):
    manifest = _load_fixture("good.yaml", tmp_path)["Sample Utility"]

    assert [mode.name for mode in manifest.modes_for(kind, active)] == expected


def test_loads_binary_install(tmp_path):
    raw = (FIXTURES / "good.yaml").read_text(encoding="utf-8")
    raw = raw.replace(
        "  kind: python\n  package: sample==1.2.3\n  entrypoint: sample",
        """  kind: binary
  assets:
    windows-x86_64:
      url: https://example.com/sample.zip
      sha256: null
      archive: zip
      exe_path: sample.exe""",
    )
    (tmp_path / "binary.yaml").write_text(raw, encoding="utf-8")

    install = load_manifests(tmp_path)["Sample Utility"].install

    assert isinstance(install, BinaryInstall)
    assert install.assets["windows-x86_64"].exe_path == "sample.exe"
    assert install.assets["windows-x86_64"].sha256 is None


def test_default_manifest_directory_is_optional():
    assert isinstance(load_manifests(), dict)
