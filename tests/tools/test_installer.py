import io
import json
import os
import subprocess
import tarfile
import zipfile
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from trawl.cli import app
from trawl.proxy import ProxySettings
from trawl.tools import installer
from trawl.tools.manifest import BinaryAsset, BinaryInstall, PythonInstall, load_manifests

FIXTURES = Path(__file__).parents[1] / "fixtures" / "manifests"
ASSET_URL = "https://example.com/tool"


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path):
    monkeypatch.setenv("TRAWL_HOME", str(tmp_path / "home"))


@pytest.fixture
def manifest(tmp_path):
    directory = tmp_path / "manifests"
    directory.mkdir()
    (directory / "tool.yaml").write_bytes((FIXTURES / "good.yaml").read_bytes())
    return replace(
        load_manifests(directory)["Sample Utility"],
        name="sample",
        install=PythonInstall(package="pkg", entrypoint="sample"),
    )


@pytest.fixture
def uv_calls(monkeypatch):
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        if argv[1] == "venv":
            Path(argv[2]).mkdir()
        if argv[1:3] == ["pip", "install"]:
            venv = Path(argv[4])
            entrypoint = (
                venv / "Scripts/sample.exe" if os.name == "nt" else venv / "bin/sample"
            )
            entrypoint.parent.mkdir()
            entrypoint.touch()
        return subprocess.CompletedProcess(argv, 0, stdout="Name: pkg\nVersion: 2.0\n")

    monkeypatch.setattr(installer, "find_uv_bin", lambda: "uv")
    monkeypatch.setattr(installer.subprocess, "run", run)
    return calls


def _install(manifest, *, latest=False, proxy=None):
    return installer.install(manifest, latest=latest, proxy=ProxySettings(proxy), progress=lambda _: None)


def _zip(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, contents in members.items():
            archive.writestr(path, contents)
    return buffer.getvalue()


def _binary(manifest, payload, *, archive="zip", exe_path="tool.exe", rename=None):
    key = f"{installer.current_platform()}-{installer.current_arch()}"
    asset = BinaryAsset(ASSET_URL, sha256(payload).hexdigest(), archive, exe_path, rename)
    return replace(manifest, install=BinaryInstall({key: asset}))


def test_python_install_calls_uv_with_pin(manifest, uv_calls):
    result = _install(manifest, proxy="http://localhost:8000")

    assert result.ok and result.version == "1.2.3"
    venv, package = [argv for argv, _ in uv_calls]
    assert venv[1] == "venv" and venv[3:5] == ["--python", "3.12"]
    assert package[1:4] == ["pip", "install", "--python"]
    assert package[4:] == [venv[2], "pkg==1.2.3"]
    assert all(options["env"]["HTTPS_PROXY"] == "http://localhost:8000" for _, options in uv_calls)
    assert installer.is_installed(manifest)
    root = installer.executable_for(manifest).parents[2]
    metadata = json.loads((root / "installed.json").read_text(encoding="utf-8"))
    assert metadata["version"] == "1.2.3" and metadata["pinned"] == "1.2.3"
    assert metadata["installed_at"]
    assert not Path(venv[2]).exists()


def test_latest_drops_pin(manifest, uv_calls):
    result = _install(manifest, latest=True)

    assert uv_calls[1][0][-1] == "pkg"
    assert result.ok and result.version == "2.0"
    assert installer.installed_version(manifest) == "2.0"
    assert installer.doctor({manifest.name: manifest})[0].state == "unpinned"


@pytest.mark.parametrize("source", ["pkg==1.2.3", "pkg @ git+https://example.com/pkg.git@v1.2.3"])
def test_existing_pin_or_direct_reference_is_preserved(manifest, uv_calls, source):
    manifest = replace(manifest, install=replace(manifest.install, package=source))

    assert _install(manifest).ok
    assert uv_calls[1][0][-1] == source


def test_binary_checksum_mismatch_fails_and_cleans(manifest, respx_mock):
    binary = _binary(manifest, b"expected")
    respx_mock.get(ASSET_URL).respond(content=b"wrong")

    result = _install(binary)

    assert not result.ok and "checksum" in result.message
    assert list(installer.tools_dir().iterdir()) == []


def test_binary_zip_extracted_and_executable(manifest, respx_mock):
    payload = _zip({"tool.exe": b"binary"})
    respx_mock.get(ASSET_URL).respond(content=payload)
    binary = _binary(manifest, payload)

    assert _install(binary).ok
    exe = installer.executable_for(binary)
    assert exe.name == "tool.exe" and exe.read_bytes() == b"binary"
    if os.name != "nt":
        assert os.access(exe, os.X_OK)
    installer.remove(binary)
    installer.remove(binary)
    assert not exe.exists()


def test_binary_rename_keeps_support_files_beside_executable(manifest, respx_mock):
    payload = _zip({"nested/tool(-k).exe": b"exe", "nested/tool_files/data": b"support"})
    respx_mock.get(ASSET_URL).respond(content=payload)
    binary = _binary(
        manifest, payload, exe_path="nested/tool.exe", rename={"nested/tool(-k).exe": "tool.exe"}
    )

    assert _install(binary).ok
    exe = installer.executable_for(binary)
    assert exe.read_bytes() == b"exe"
    assert (exe.parent / "tool_files/data").read_bytes() == b"support"
    assert not (exe.parent / "tool(-k).exe").exists()


@pytest.mark.parametrize("archive", ["zip", "tar.gz"])
@pytest.mark.parametrize("member", ["../outside", "/outside", "C:/outside", "folder\\..\\outside"])
def test_binary_rejects_archive_escape(manifest, respx_mock, archive, member):
    if archive == "zip":
        payload = _zip({member: b"outside"})
    else:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
            info = tarfile.TarInfo(member)
            info.size = 7
            tar.addfile(info, io.BytesIO(b"outside"))
        payload = buffer.getvalue()
    respx_mock.get(ASSET_URL).respond(content=payload)
    binary = _binary(manifest, payload, archive=archive)

    result = _install(binary)

    assert not result.ok and "unsafe" in result.message
    assert list(installer.tools_dir().iterdir()) == []


def test_binary_rejects_tar_links(manifest, respx_mock):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        info = tarfile.TarInfo("tool.exe")
        info.type = tarfile.SYMTYPE
        info.linkname = "../outside"
        tar.addfile(info)
    payload = buffer.getvalue()
    respx_mock.get(ASSET_URL).respond(content=payload)

    result = _install(_binary(manifest, payload, archive="tar.gz"))

    assert not result.ok and "unsafe" in result.message


def test_failed_install_leaves_no_dir(manifest, uv_calls, monkeypatch):
    original = installer.subprocess.run

    def fail_install(argv, **kwargs):
        if argv[1:3] == ["pip", "install"]:
            raise subprocess.CalledProcessError(1, argv)
        return original(argv, **kwargs)

    monkeypatch.setattr(installer.subprocess, "run", fail_install)

    assert not _install(manifest).ok
    assert list(installer.tools_dir().iterdir()) == []


def test_failed_reinstall_preserves_existing_install(manifest, uv_calls, monkeypatch):
    assert _install(manifest).ok
    updated = replace(manifest, version="2.0")

    def fail(argv, **kwargs):
        raise subprocess.CalledProcessError(1, argv)

    monkeypatch.setattr(installer.subprocess, "run", fail)
    assert not _install(updated).ok
    assert installer.installed_version(updated) == "1.2.3"
    assert installer.executable_for(updated).is_file()


def test_unsupported_platform_reports_unavailable(manifest, monkeypatch):
    monkeypatch.setattr(installer, "current_platform", lambda: "windows")
    monkeypatch.setattr(installer, "find_uv_bin", lambda: pytest.fail("must not call uv"))
    manifest = replace(manifest, platforms=["linux"])

    assert not installer.is_supported(manifest)
    result = _install(manifest)
    assert not result.ok and result.message == "unavailable on windows"
    assert installer.doctor({manifest.name: manifest})[0].state == "unsupported"


def test_doctor_states(manifest, monkeypatch, uv_calls):
    def state(tool):
        return installer.doctor({tool.name: tool})[0].state

    assert state(manifest) == "missing"
    assert _install(manifest).ok
    assert state(manifest) == "ok"
    assert state(replace(manifest, version="9")) == "unpinned"

    def probe(argv, **kwargs):
        return subprocess.CompletedProcess(argv, int(argv[-1] != "--help"))

    monkeypatch.setattr(installer.subprocess, "run", probe)
    assert state(manifest) == "ok"
    monkeypatch.setattr(installer.subprocess, "run", lambda argv, **_: subprocess.CompletedProcess(argv, 1))
    assert state(manifest) == "broken"
    installer.executable_for(manifest).unlink()
    assert state(manifest) == "broken"


@pytest.mark.parametrize(("platform", "path"), [
    ("windows", "venv/Scripts/sample.exe"),
    ("macos", "venv/bin/sample"),
    ("linux", "venv/bin/sample"),
])
def test_executable_path_windows_vs_posix(manifest, monkeypatch, platform, path):
    monkeypatch.setattr(installer, "current_platform", lambda: platform)
    assert installer.executable_for(manifest) == installer.tools_dir() / "sample" / path


def test_tools_list_empty(tmp_path):
    result = CliRunner().invoke(app, ["tools", "--manifests-dir", str(tmp_path), "list"])

    assert result.exit_code == 0 and "No tool manifests" in result.output


def test_tools_list_fixture_shows_credit_and_maintenance(tmp_path):
    directory = tmp_path / "manifests"
    directory.mkdir()
    raw = (FIXTURES / "good.yaml").read_text(encoding="utf-8")
    (directory / "tool.yaml").write_text(raw + "\nmaintained: false\n", encoding="utf-8")
    result = CliRunner().invoke(
        app, ["tools", "--manifests-dir", str(directory), "list"], env={"COLUMNS": "60"}
    )

    assert result.exit_code == 0
    assert all(value in result.output for value in (
        "Sample Utility", "maintained", "no", "Sample Project", "MIT", "https://example.com/sample",
    ))


def test_update_reinstalls_only_previously_installed_versions(manifest, uv_calls, monkeypatch, tmp_path):
    from trawl.tools import commands

    assert _install(manifest).ok
    updated = replace(manifest, version="2.0")
    missing = replace(updated, name="missing")
    monkeypatch.setattr(commands, "load_manifests", lambda _: {"sample": updated, "missing": missing})
    refreshes = []

    def refresh(*, refresh):
        refreshes.append(refresh)
        return SimpleNamespace(notice=None)

    monkeypatch.setattr(commands, "load_framework", refresh)
    result = CliRunner().invoke(app, ["tools", "update"])

    assert result.exit_code == 0 and refreshes == [True]
    assert installer.installed_version(updated) == "2.0"
    assert not installer.is_installed(missing)
