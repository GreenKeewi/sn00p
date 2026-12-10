import platform
import sys
import sysconfig
from typing import Literal


def current_platform() -> Literal["windows", "macos", "linux"]:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "linux"
    raise ValueError(f"unsupported platform: {sys.platform}")


def current_arch() -> Literal["x86_64", "arm64"]:
    machine = platform.machine().lower()
    if not machine and sys.platform == "win32":
        machine = sysconfig.get_platform().removeprefix("win-").lower()
    if machine in {"amd64", "x86_64"}:
        return "x86_64"
    if machine in {"arm64", "aarch64"}:
        return "arm64"
    raise ValueError(f"unsupported architecture: {machine}")
