import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

import httpx

from trawl.paths import cache_dir

FRAMEWORK_URL = "https://raw.githubusercontent.com/lockfale/OSINT-Framework/master/public/arf.json"
_SNAPSHOT_DATE = "2026-12-09"
_MAX_CACHE_AGE = timedelta(days=7)


@dataclass(frozen=True)
class FrameworkEntry:
    name: str
    url: str
    category_path: tuple[str, ...]
    description: str | None
    status: str | None
    pricing: str | None
    opsec: str | None
    registration: bool | None
    api: bool | None
    local_install: bool | None
    deprecated: bool | None
    input: str | None


@dataclass
class CatalogueLoad:
    entries: list[FrameworkEntry]
    source: Literal["cache", "network", "snapshot"]
    fetched_at: datetime | None
    notice: str | None


def _entries(node: dict, path: tuple[str, ...] = ()) -> list[FrameworkEntry]:
    name = node["name"]
    if not isinstance(name, str) or not name:
        raise ValueError("invalid catalogue entry name")
    if "children" in node:
        child_path = path if name == "OSINT Framework" and not path else (*path, name)
        return [entry for child in node["children"] for entry in _entries(child, child_path)]
    url = node["url"]
    if not isinstance(url, str) or not url:
        raise ValueError("invalid catalogue entry URL")
    return [FrameworkEntry(
        name, url, path, node.get("description"), node.get("status"),
        node.get("pricing"), node.get("opsec"), node.get("registration"),
        node.get("api"), node.get("localInstall"), node.get("deprecated"), node.get("input"),
    )]


def _decode(payload: bytes) -> list[FrameworkEntry]:
    root = json.loads(payload)
    if not isinstance(root, dict) or root.get("name") != "OSINT Framework" or "children" not in root:
        raise ValueError("invalid OSINT Framework catalogue")
    entries = _entries(root)
    if not entries:
        raise ValueError("empty OSINT Framework catalogue")
    return entries


def _read_cache(cache: Path) -> tuple[list[FrameworkEntry], datetime | None, str | None, str | None]:
    try:
        payload = (cache / "arf.json").read_bytes()
        entries = _decode(payload)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return [], None, None, None
    digest = sha256(payload).hexdigest()
    try:
        metadata = json.loads((cache / "arf.meta.json").read_text(encoding="utf-8"))
        if metadata.get("sha256", digest) != digest:
            raise ValueError("cache metadata does not match catalogue")
        fetched_at = datetime.fromisoformat(metadata["fetched_at"]).astimezone(timezone.utc)
        etag = metadata.get("etag")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return entries, None, None, digest
    return entries, fetched_at, etag if isinstance(etag, str) else None, digest


def _write_atomic(path: Path, payload: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temporary_path = Path(temp.name)
    try:
        temporary_path.write_bytes(payload)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _fetch(client: httpx.Client, etag: str | None) -> httpx.Response:
    headers = {"If-None-Match": etag} if etag else {}
    return client.get(FRAMEWORK_URL, headers=headers, timeout=15.0)


def load_framework(refresh: bool = False, client: httpx.Client | None = None) -> CatalogueLoad:
    cache = cache_dir()
    entries, fetched_at, etag, digest = _read_cache(cache)
    age = datetime.now(timezone.utc) - fetched_at if fetched_at is not None else None
    if not refresh and age is not None and timedelta(0) <= age < _MAX_CACHE_AGE:
        return CatalogueLoad(entries, "cache", fetched_at, None)

    try:
        if client is None:
            with httpx.Client() as default_client:
                response = _fetch(default_client, etag)
        else:
            response = _fetch(client, etag)
        if response.status_code == 304 and etag and digest:
            updated_entries, source = entries, "cache"
        else:
            response.raise_for_status()
            updated_entries, source = _decode(response.content), "network"
    except (httpx.HTTPError, ValueError, KeyError, TypeError, RecursionError):
        if entries:
            return CatalogueLoad(entries, "cache", fetched_at, "OSINT Framework unavailable; using cached catalogue.")
        snapshot = files("trawl.catalogue").joinpath("data").joinpath("arf.snapshot.json")
        return CatalogueLoad(
            _decode(snapshot.read_bytes()), "snapshot", None,
            f"OSINT Framework unavailable; using offline snapshot from {_SNAPSHOT_DATE}.",
        )

    updated_at = datetime.now(timezone.utc)
    if source == "network":
        etag = response.headers.get("etag")
        digest = sha256(response.content).hexdigest()
    metadata = {"fetched_at": updated_at.isoformat(), "etag": etag, "sha256": digest}
    try:
        if source == "network":
            _write_atomic(cache / "arf.json", response.content)
        _write_atomic(cache / "arf.meta.json", json.dumps(metadata).encode("utf-8"))
    except OSError:
        return CatalogueLoad(updated_entries, source, updated_at, "Could not update the OSINT Framework cache.")
    return CatalogueLoad(updated_entries, source, updated_at, None)
