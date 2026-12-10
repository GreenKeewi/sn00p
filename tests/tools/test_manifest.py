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
    assert manifest.parser == "exiftool"
    assert manifest.timeout_s == 300
    assert manifest.proxy_flag == ["--proxy", "{proxy}"]
    assert manifest.success_exit_codes == [0]
    assert manifest.maintained is True


def test_loads_success_exit_codes_and_maintenance(tmp_path):
    raw = (FIXTURES / "good.yaml").read_text(encoding="utf-8")
    (tmp_path / "tool.yaml").write_text(
        raw + "\nsuccess_exit_codes: [0, 1]\nmaintained: false\n", encoding="utf-8"
    )
    manifest = load_manifests(tmp_path)["Sample Utility"]

    assert manifest.success_exit_codes == [0, 1]
    assert manifest.maintained is False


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
      exe_path: sample.exe
      rename:
        sample(-k).exe: sample.exe""",
    )
    (tmp_path / "binary.yaml").write_text(raw, encoding="utf-8")

    install = load_manifests(tmp_path)["Sample Utility"].install

    assert isinstance(install, BinaryInstall)
    assert install.assets["windows-x86_64"].exe_path == "sample.exe"
    assert install.assets["windows-x86_64"].sha256 is None
    assert install.assets["windows-x86_64"].rename == {"sample(-k).exe": "sample.exe"}


@pytest.mark.parametrize(("extra", "reason"), [
    ("success_exit_codes: [true]", "success_exit_codes"),
    ("success_exit_codes: []", "success_exit_codes"),
    ('maintained: "false"', "maintained"),
])
def test_rejects_invalid_ruling_fields(extra, reason, tmp_path):
    raw = (FIXTURES / "good.yaml").read_text(encoding="utf-8")
    (tmp_path / "tool.yaml").write_text(raw + "\n" + extra, encoding="utf-8")

    with pytest.raises(ManifestError, match=reason):
        load_manifests(tmp_path)


def test_default_manifest_directory_is_optional():
    assert isinstance(load_manifests(), dict)


def test_rejects_unregistered_parser(tmp_path):
    path = tmp_path / "bad_parser.yaml"
    raw = (FIXTURES / "good.yaml").read_text(encoding="utf-8")
    path.write_text(
        raw.replace("parser: exiftool", "parser: unregistered_parser"),
        encoding="utf-8",
    )

    with pytest.raises(ManifestError, match="unknown parser id 'unregistered_parser'") as error:
        load_manifests(tmp_path)

    assert error.value.path == path


def test_active_mode_replaces_passive_mode_instead_of_running_both():
    manifests = load_manifests()
    holehe = manifests["holehe"]
    assert [m.name for m in holehe.modes_for("email", active=False)] == ["default"]
    assert [m.name for m in holehe.modes_for("email", active=True)] == ["active"]
    harvester = manifests["theHarvester"]
    assert [m.name for m in harvester.modes_for("domain", active=True)] == ["dns-brute", "dns-resolve"]
