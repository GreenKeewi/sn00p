import os
from pathlib import Path

from platformdirs import user_cache_dir, user_data_dir


def data_dir() -> Path:
    override = os.environ.get("TRAWL_HOME")
    directory = Path(override) if override else Path(user_data_dir("trawl"))
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def cache_dir() -> Path:
    override = os.environ.get("TRAWL_HOME")
    directory = Path(override) / "cache" if override else Path(user_cache_dir("trawl"))
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def tools_dir() -> Path:
    directory = data_dir() / "tools"
    directory.mkdir(parents=True, exist_ok=True)
    return directory
