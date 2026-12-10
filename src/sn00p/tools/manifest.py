from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path, PureWindowsPath
from string import Formatter
from typing import Literal

import yaml

from sn00p.detect import TOOL_TYPES


@dataclass(frozen=True)
class ToolMode:
    name: str
    opsec: Literal["passive", "active"]
    args: list[str]
    target_kinds: list[str]
    replaces: str | None = None  # an active mode that supersedes a passive one (don't run both)


@dataclass(frozen=True)
class PythonInstall:
    kind: Literal["python"] = field(default="python", kw_only=True)
    package: str
    python: str = field(default="3.12", kw_only=True)
    entrypoint: str


@dataclass(frozen=True)
class BinaryAsset:
    url: str
    sha256: str | None
    archive: Literal["zip", "tar.gz", "none"]
    exe_path: str
    rename: dict[str, str] | None = None


@dataclass(frozen=True)
class BinaryInstall:
    kind: Literal["binary"] = field(default="binary", kw_only=True)
    assets: dict[str, BinaryAsset]


@dataclass(frozen=True)
class ToolManifest:
    name: str
    author: str
    license: str
    repo: str
    description: str
    version: str
    install: PythonInstall | BinaryInstall
    command: list[str]
    modes: list[ToolMode]
    output: Literal["stdout_json", "stdout_text", "file_json", "file_csv"]
    output_file: str | None
    parser: str
    timeout_s: int = field(default=300, kw_only=True)
    platforms: list[Literal["windows", "macos", "linux"]]
    proxy: Literal["flag", "env", "none"]
    proxy_flag: list[str] | None
    api_key: str | None = None
    success_exit_codes: list[int] = field(default_factory=lambda: [0])
    maintained: bool = True

    def modes_for(self, kind: str, active: bool) -> list[ToolMode]:
        chosen = [
            mode for mode in self.modes
            if kind in mode.target_kinds and (active or mode.opsec == "passive")
        ]
        replaced = {mode.replaces for mode in chosen if mode.replaces}
        return [mode for mode in chosen if mode.name not in replaced]


class ManifestError(ValueError):
    def __init__(self, path: Path | str, reason: str):
        self.path = path
        self.reason = reason
        super().__init__(f"{path}: {reason}")


def _text(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a nonempty string")
    return value


def _optional_text(data: dict, key: str) -> str | None:
    return _text(data, key) if data.get(key) is not None else None


def _strings(data: dict, key: str) -> list[str]:
    value = data.get(key)
    if not isinstance(value, list) or not all(isinstance(token, str) for token in value):
        raise ValueError(f"{key} must be a list of strings")
    return value


def _choice(data: dict, key: str, choices: set[str]) -> str:
    value = _text(data, key)
    if value not in choices:
        raise ValueError(f"{key} must be one of {', '.join(sorted(choices))}")
    return value


def _rename(data: dict) -> dict[str, str] | None:
    rename = data.get("rename")
    if rename is not None and (
        not isinstance(rename, dict)
        or not all(isinstance(part, str) and part.strip() for pair in rename.items() for part in pair)
    ):
        raise ValueError("rename must map archive member paths to final names")
    return rename


def _install(data: dict) -> PythonInstall | BinaryInstall:
    kind = _choice(data, "kind", {"python", "binary"})
    if kind == "python":
        return PythonInstall(
            package=_text(data, "package"),
            entrypoint=_text(data, "entrypoint"),
            python=_text(data, "python") if "python" in data else "3.12",
        )
    configured_assets = data.get("assets")
    if not isinstance(configured_assets, dict) or not configured_assets:
        raise ValueError("binary assets must be a nonempty mapping")
    assets = {
        platform: BinaryAsset(
            url=_text(asset, "url"),
            sha256=_optional_text(asset, "sha256"),
            archive=_choice(asset, "archive", {"zip", "tar.gz", "none"}),
            exe_path=_text(asset, "exe_path"),
            rename=_rename(asset),
        )
        for platform, asset in configured_assets.items()
    }
    return BinaryInstall(assets=assets)


def _mode(data: dict) -> ToolMode:
    kinds = _strings(data, "target_kinds")
    if not kinds or set(kinds) - TOOL_TYPES:
        raise ValueError("mode target_kinds must contain supported tool target types")
    replaces = data.get("replaces")
    if replaces is not None and not isinstance(replaces, str):
        raise ValueError("mode replaces must be a mode name")
    return ToolMode(
        _text(data, "name"), _choice(data, "opsec", {"passive", "active"}), _strings(data, "args"), kinds, replaces,
    )


def _parse(data: dict) -> ToolManifest:
    identity = {key: _text(data, key) for key in ("name", "author", "license", "repo", "description", "version")}
    command = _strings(data, "command")
    if not command or not command[0]:
        raise ValueError("command must start with an executable")
    raw_modes = data.get("modes")
    if not isinstance(raw_modes, list) or not raw_modes:
        raise ValueError("modes must be a nonempty list")
    modes = [_mode(mode) for mode in raw_modes]
    for mode in modes:
        if not any(
            field_name == "value"
            for token in (*command, *mode.args)
            for _, field_name, _, _ in Formatter().parse(token)
        ):
            raise ValueError(f"command plus mode {mode.name!r} args must include {{value}}")

    proxy = _choice(data, "proxy", {"flag", "env", "none"})
    proxy_flag = _strings(data, "proxy_flag") if data.get("proxy_flag") is not None else None
    if proxy == "flag" and not proxy_flag:
        raise ValueError("proxy_flag is required when proxy is flag")

    platforms = _strings(data, "platforms")
    if not platforms or set(platforms) - {"windows", "macos", "linux"}:
        raise ValueError("platforms must contain supported operating systems")
    timeout = data.get("timeout_s", 300)
    if type(timeout) is not int or timeout <= 0:
        raise ValueError("timeout_s must be a positive integer")
    output_file = _optional_text(data, "output_file")
    if output_file:
        path = PureWindowsPath(output_file)
        if path.anchor or ".." in path.parts:
            raise ValueError("output_file must be relative to out_dir")
    success_exit_codes = data.get("success_exit_codes", [0])
    if (not isinstance(success_exit_codes, list) or not success_exit_codes
            or not all(type(code) is int for code in success_exit_codes)):
        raise ValueError("success_exit_codes must be a nonempty list of integers")
    maintained = data.get("maintained", True)
    if type(maintained) is not bool:
        raise ValueError("maintained must be a boolean")

    return ToolManifest(
        **identity,
        install=_install(data["install"]),
        command=command,
        modes=modes,
        output=_choice(data, "output", {"stdout_json", "stdout_text", "file_json", "file_csv"}),
        output_file=output_file,
        parser=_text(data, "parser"),
        timeout_s=timeout,
        platforms=platforms,
        proxy=proxy,
        proxy_flag=proxy_flag,
        api_key=_optional_text(data, "api_key"),
        success_exit_codes=success_exit_codes,
        maintained=maintained,
    )


def load_manifests(dir: Path | None = None) -> dict[str, ToolManifest]:
    from sn00p.tools.parsers import REGISTRY

    root = dir if dir is not None else files("sn00p.tools").joinpath("manifests")
    if dir is None and not root.is_dir():
        return {}
    manifests: dict[str, ToolManifest] = {}
    for path in sorted(root.iterdir(), key=lambda item: item.name):
        if not path.is_file() or not path.name.endswith((".yaml", ".yml")):
            continue
        location = path if isinstance(path, Path) else str(path)
        try:
            manifest = _parse(yaml.safe_load(path.read_text(encoding="utf-8")))
            if manifest.parser not in REGISTRY:
                raise ValueError(f"unknown parser id {manifest.parser!r}")
            if manifest.name in manifests:
                raise ValueError(f"duplicate tool name {manifest.name!r}")
        except (OSError, yaml.YAMLError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise ManifestError(location, str(error)) from error
        manifests[manifest.name] = manifest
    return manifests
