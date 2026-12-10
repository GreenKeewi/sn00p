import json
import os
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path

import keyring
from filelock import FileLock
from keyring.errors import NoKeyringError, PasswordDeleteError

from sn00p.paths import atomic_write, data_dir
from sn00p.proxy import parse_proxy

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

_SERVICE = "sn00p"
_INDEX_SERVICE = "sn00p.config"


def _index_name() -> str:
    scope = os.path.normcase(str(data_dir().resolve()))
    return "api-key-names-" + sha256(scope.encode("utf-8")).hexdigest()


def _config_lock() -> FileLock:
    return FileLock(data_dir() / ".config.lock", timeout=10)


@dataclass(frozen=True)
class Config:
    proxy: str | None = None
    cases_dir: Path | None = None
    concurrency: int = 4
    update_check: bool = True
    theme: str | None = None

    def __post_init__(self) -> None:
        if self.proxy is not None:
            parse_proxy(self.proxy)
        if type(self.concurrency) is not int or self.concurrency < 1:
            raise ValueError("concurrency must be a positive integer")
        if type(self.update_check) is not bool:
            raise ValueError("update_check must be on or off")

    @classmethod
    def load(cls) -> "Config":
        path = data_dir() / "config.toml"
        try:
            settings = tomllib.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls()
        cases_dir = settings.get("cases_dir")
        theme = settings.get("theme")
        return cls(
            proxy=settings.get("proxy"),
            cases_dir=Path(cases_dir) if cases_dir is not None else None,
            concurrency=settings.get("concurrency", 4),
            update_check=settings.get("update_check", True),
            theme=theme if isinstance(theme, str) else None,
        )

    def save(self) -> None:
        lines = [f"concurrency = {self.concurrency}"]
        if self.proxy is not None:
            lines.append("proxy = " + json.dumps(self.proxy, ensure_ascii=False))
        if self.cases_dir is not None:
            lines.append("cases_dir = " + json.dumps(str(self.cases_dir), ensure_ascii=False))
        if not self.update_check:
            lines.append("update_check = false")
        if self.theme is not None:
            lines.append("theme = " + json.dumps(self.theme, ensure_ascii=False))
        atomic_write(data_dir() / "config.toml", ("\n".join(lines) + "\n").encode("utf-8"))


def update_setting(name: str, value: str | None) -> None:
    with _config_lock():
        config = Config.load()
        if name == "proxy":
            updated = replace(config, proxy=parse_proxy(value).url if value is not None else None)
        elif name == "cases_dir":
            updated = replace(config, cases_dir=Path(value) if value is not None else None)
        elif name == "concurrency":
            try:
                concurrency = int(value) if value is not None else Config().concurrency
            except ValueError as error:
                raise ValueError("concurrency must be a positive integer") from error
            updated = replace(config, concurrency=concurrency)
        elif name == "update_check":
            if value not in {None, "on", "off"}:
                raise ValueError("update_check must be on or off")
            updated = replace(config, update_check=value != "off")
        elif name == "theme":
            from textual.theme import BUILTIN_THEMES

            if value is not None and value not in BUILTIN_THEMES:
                choices = ", ".join(sorted(BUILTIN_THEMES))
                raise ValueError(f"Unknown theme {value!r}. Choose one of {choices}.")
            updated = replace(config, theme=value)
        else:
            raise ValueError(f"unknown config setting {name!r}")
        updated.save()


def get_api_key(name: str) -> str | None:
    try:
        return keyring.get_password(_SERVICE, name)
    except NoKeyringError:
        return None


def api_key_names() -> list[str]:
    try:
        names = keyring.get_password(_INDEX_SERVICE, _index_name())
    except NoKeyringError:
        return []
    return sorted(set(json.loads(names))) if names else []


def set_api_key(name: str, value: str) -> None:
    with _config_lock():
        names = api_key_names()
        if name not in names:
            # Record the name before storing the secret so successful writes stay discoverable.
            keyring.set_password(_INDEX_SERVICE, _index_name(), json.dumps(sorted([*names, name])))
        keyring.set_password(_SERVICE, name, value)


def delete_api_key(name: str) -> None:
    with _config_lock():
        try:
            keyring.delete_password(_SERVICE, name)
        except PasswordDeleteError:
            if get_api_key(name) is not None:
                raise

        names = api_key_names()
        if name in names:
            names.remove(name)
            if names:
                keyring.set_password(_INDEX_SERVICE, _index_name(), json.dumps(names))
            else:
                keyring.delete_password(_INDEX_SERVICE, _index_name())
