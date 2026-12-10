import json
import os
import shutil
import stat
import subprocess
import tarfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import Literal

import httpx
from filelock import FileLock
from packaging.requirements import InvalidRequirement, Requirement
from uv import find_uv_bin

from sn00p.paths import data_dir, tools_dir
from sn00p.platform import current_arch, current_platform
from sn00p.proxy import ProxySettings
from sn00p.tools.manifest import BinaryAsset, BinaryInstall, PythonInstall, ToolManifest


@dataclass(frozen=True)
class InstallResult:
    ok: bool
    version: str
    message: str


@dataclass(frozen=True)
class DoctorItem:
    tool: str
    state: Literal["ok", "missing", "broken", "unpinned", "unsupported"]
    message: str


def _relative_path(value: str) -> Path:
    path = PureWindowsPath(value)
    if path.anchor or not path.parts or any(
        part == ".." or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
        or any(char in '<>:"|?*' or ord(char) < 32 for char in part)
        for part in path.parts
    ):
        raise ValueError(f"unsafe path: {value!r}")
    return Path(*path.parts)


def _name(value: str) -> str:
    path = _relative_path(value)
    if len(path.parts) != 1 or path.name != value:
        raise ValueError(f"unsafe name: {value!r}")
    return path.name


def _asset(config: BinaryInstall) -> BinaryAsset:
    return config.assets[f"{current_platform()}-{current_arch()}"]


def is_supported(m: ToolManifest) -> bool:
    try:
        if current_platform() not in m.platforms:
            return False
        if isinstance(m.install, BinaryInstall):
            _asset(m.install)
    except (KeyError, ValueError):
        return False
    return True


def _unavailable() -> str:
    try:
        return f"unavailable on {current_platform()}"
    except ValueError:
        return "unavailable on this platform"


def _executable_path(m: ToolManifest) -> Path:
    if isinstance(m.install, PythonInstall):
        entrypoint = _name(m.install.entrypoint)
        if current_platform() == "windows":
            return Path("venv", "Scripts", f"{entrypoint}.exe")
        return Path("venv", "bin", entrypoint)
    asset = _asset(m.install)
    name = (asset.rename or {}).get(asset.exe_path, _relative_path(asset.exe_path).name)
    return Path("bin", _name(name))


def executable_for(m: ToolManifest) -> Path:
    return tools_dir().resolve() / _name(m.name) / _executable_path(m)


def installed_version(m: ToolManifest) -> str | None:
    record = tools_dir() / _name(m.name) / "installed.json"
    try:
        version = json.loads(record.read_text(encoding="utf-8"))["version"]
        return version if isinstance(version, str) and version else None
    except (FileNotFoundError, KeyError, TypeError, ValueError):
        return None


def is_installed(m: ToolManifest) -> bool:
    return is_supported(m) and installed_version(m) is not None and executable_for(m).is_file()


def _lock(tool: str) -> FileLock:
    directory = data_dir() / "tool-locks"
    directory.mkdir(exist_ok=True)
    return FileLock(directory / f"{tool.casefold()}.lock", timeout=30)


def remove(m: ToolManifest) -> None:
    name = _name(m.name)
    with _lock(name):
        root = tools_dir() / name
        if root.exists():
            shutil.rmtree(root)


def _install_python(m: ToolManifest, config: PythonInstall, stage: Path, latest: bool, proxy: ProxySettings) -> str:
    requirement = Requirement(config.package)
    if requirement.url and latest:
        raise ValueError("--latest is only available for Python index packages")
    package = requirement.name
    if requirement.extras:
        package += f"[{','.join(sorted(requirement.extras))}]"
    if requirement.url:
        package = config.package
    elif not latest:
        package += f"=={m.version}"

    uv = find_uv_bin()
    venv = str(stage / "venv")
    env = os.environ.copy()
    if proxy.url:
        # An inherited NO_PROXY must not bypass an explicit download proxy.
        env = {key: value for key, value in env.items() if key.lower() != "no_proxy"}
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            env[key.lower()] = env[key] = proxy.url

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([uv, *args], check=True, capture_output=True, text=True, env=env)

    run("venv", venv, "--python", config.python, "--relocatable")
    run("pip", "install", "--python", venv, package)
    if not latest:
        return m.version
    info = run("pip", "show", "--python", venv, requirement.name)
    for line in info.stdout.splitlines():
        if line.startswith("Version: "):
            return line.removeprefix("Version: ").strip()
    raise ValueError("could not determine installed package version")


def _download(asset: BinaryAsset, path: Path, proxy: ProxySettings) -> None:
    digest = sha256()
    with httpx.Client(proxy=proxy.url, trust_env=proxy.url is None, follow_redirects=True) as client:
        with client.stream("GET", asset.url) as response:
            response.raise_for_status()
            with path.open("wb") as archive:
                for chunk in response.iter_bytes():
                    digest.update(chunk)
                    archive.write(chunk)
    if asset.sha256 and digest.hexdigest().casefold() != asset.sha256.casefold():
        raise ValueError("binary checksum mismatch")


def _extract(archive: Path, root: Path, format: Literal["zip", "tar.gz", "none"]) -> None:
    if format == "zip":
        with zipfile.ZipFile(archive) as zipped:
            for member in zipped.infolist():
                path = root / _relative_path(member.filename)
                if stat.S_ISLNK(member.external_attr >> 16):
                    raise ValueError(f"unsafe ZIP link: {member.filename!r}")
                if member.is_dir():
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with zipped.open(member) as source, path.open("xb") as dest:
                        shutil.copyfileobj(source, dest)
    else:
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar:
                if member.isdir() and member.name in {".", "./"}:
                    continue  # A tar of the current directory can include its root.
                path = root / _relative_path(member.name)
                if member.isdir():
                    path.mkdir(parents=True, exist_ok=True)
                elif member.isfile():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(member) as source, path.open("xb") as dest:
                        shutil.copyfileobj(source, dest)
                else:
                    raise ValueError(f"unsafe TAR member: {member.name!r}")


def _install_binary(m: ToolManifest, asset: BinaryAsset, stage: Path, latest: bool, proxy: ProxySettings) -> str:
    if latest:
        raise ValueError("--latest is only available for Python index packages")
    archive = stage.parent / "download"
    _download(asset, archive, proxy)
    bin_dir = stage / "bin"
    exe = stage / _executable_path(m)
    if asset.archive == "none":
        bin_dir.mkdir()
        archive.rename(exe)
    else:
        unpacked = stage.parent / "unpacked"
        unpacked.mkdir()
        _extract(archive, unpacked, asset.archive)
        member_path = _relative_path(asset.exe_path)
        for source, renamed in (asset.rename or {}).items():
            original = _relative_path(source)
            destination = original.with_name(_name(renamed))
            if (unpacked / destination).exists() or not (unpacked / original).is_file():
                raise ValueError(f"cannot rename archive member {source!r}")
            (unpacked / original).rename(unpacked / destination)
            if member_path == original:
                member_path = destination
        # Keep any libraries and data beside the executable when flattening a release wrapper.
        (unpacked / member_path.parent).rename(bin_dir)
    if os.name != "nt":
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return m.version


def _publish(stage: Path, destination: Path) -> None:
    if not destination.exists():
        stage.rename(destination)
        return
    previous = stage.parent / "previous"
    destination.rename(previous)
    try:
        stage.rename(destination)
    except BaseException:
        previous.rename(destination)
        raise


def install(
    m: ToolManifest, *, latest: bool = False, proxy: ProxySettings, progress: Callable[[str], None]
) -> InstallResult:
    if not is_supported(m):
        return InstallResult(False, m.version, _unavailable())
    try:
        name = _name(m.name)
        root = tools_dir().resolve()
        with _lock(name), TemporaryDirectory(prefix=".install-", dir=root) as work:
            stage = Path(work) / "tool"
            stage.mkdir()
            progress(f"Installing {name}...")
            if isinstance(m.install, PythonInstall):
                version = _install_python(m, m.install, stage, latest, proxy)
            else:
                version = _install_binary(m, _asset(m.install), stage, latest, proxy)
            if not (stage / _executable_path(m)).is_file():
                raise ValueError("installed executable is missing")
            record = {"version": version, "pinned": m.version, "installed_at": datetime.now(timezone.utc).isoformat()}
            (stage / "installed.json").write_text(json.dumps(record), encoding="utf-8")
            _publish(stage, root / name)
        return InstallResult(True, version, f"installed {version}")
    except subprocess.CalledProcessError as error:
        return InstallResult(False, m.version, f"uv failed (exit {error.returncode})")
    except httpx.HTTPError:
        return InstallResult(False, m.version, "binary download failed")
    except InvalidRequirement:
        return InstallResult(False, m.version, "invalid Python package requirement")
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as error:
        return InstallResult(False, m.version, str(error))


def _responds(executable: Path) -> bool:
    for flag in ("--version", "--help"):
        try:
            result = subprocess.run(
                [str(executable), flag], stdin=subprocess.DEVNULL, capture_output=True,
                timeout=10, cwd=executable.parent,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        if result.returncode == 0:
            return True
    return False


def doctor(manifests: dict[str, ToolManifest]) -> list[DoctorItem]:
    items = []
    for m in manifests.values():
        if not is_supported(m):
            item = DoctorItem(m.name, "unsupported", _unavailable())
        elif not (tools_dir() / _name(m.name)).exists():
            item = DoctorItem(m.name, "missing", f"run sn00p tools install {m.name}")
        elif not (version := installed_version(m)):
            item = DoctorItem(m.name, "broken", "install metadata missing or invalid")
        elif not (executable := executable_for(m)).is_file():
            item = DoctorItem(m.name, "broken", "executable missing")
        elif not _responds(executable):
            item = DoctorItem(m.name, "broken", "executable did not respond to --version or --help")
        elif version != m.version:
            item = DoctorItem(m.name, "unpinned", f"installed {version}, pinned {m.version}")
        else:
            item = DoctorItem(m.name, "ok", f"installed {version}")
        items.append(item)
    return items
