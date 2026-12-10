"""Check for sn00p releases.

Call cached_notice() from the CLI or workspace for an optional release notice.
It may make a short network request when the daily cache expires. Run it in a
worker thread if the caller needs to keep the interface responsive.
"""

import json
import re
import time

import httpx
from filelock import FileLock, Timeout
from packaging.version import Version

from sn00p import __version__
from sn00p.config import Config
from sn00p.paths import atomic_write, data_dir

REPO = "https://github.com/GreenKeewi/sn00p"
_RELEASE_API = "https://api.github.com/repos/GreenKeewi/sn00p/releases/latest"
_CHECK_INTERVAL = 24 * 60 * 60
_TAG = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")


def latest_release(proxy: str | None) -> str | None:
    """Return the latest release tag, or None when it can't be checked."""
    try:
        response = httpx.get(
            _RELEASE_API, timeout=3.0, proxy=proxy, trust_env=proxy is None,
            headers={"Accept": "application/vnd.github+json"},
        )
        response.raise_for_status()
        tag = response.json()["tag_name"]
    except (httpx.HTTPError, httpx.InvalidURL, ImportError, KeyError, TypeError, ValueError):
        return None
    return tag if isinstance(tag, str) and _TAG.fullmatch(tag) else None


def is_newer(tag: str) -> bool:
    return Version(tag[1:]) > Version(__version__)


def cached_notice() -> str | None:
    """Return a notice for a newer release, checking at most once per 24 hours."""
    try:
        config = Config.load()
        if not config.update_check or config.proxy is not None:
            return None
        cache = data_dir() / "update-check.json"
        with FileLock(cache.with_suffix(".lock"), timeout=0):
            try:
                fresh = time.time() - cache.stat().st_mtime < _CHECK_INTERVAL
            except FileNotFoundError:
                fresh = False
            if fresh:
                tag = json.loads(cache.read_bytes())
            else:
                tag = latest_release(None)
                atomic_write(cache, json.dumps(tag).encode("utf-8"))
    except (OSError, Timeout, TypeError, ValueError):
        return None
    if isinstance(tag, str) and _TAG.fullmatch(tag) and is_newer(tag):
        return f"sn00p {tag[1:]} is out · run sn00p update"
    return None
