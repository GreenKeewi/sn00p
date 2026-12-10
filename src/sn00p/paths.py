import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from platformdirs import user_cache_dir, user_data_dir, user_documents_dir

from sn00p.models import Target

_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def data_dir() -> Path:
    override = os.environ.get("SN00P_HOME")
    directory = Path(override) if override else Path(user_data_dir("sn00p"))
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def cache_dir() -> Path:
    override = os.environ.get("SN00P_HOME")
    directory = Path(override) / "cache" if override else Path(user_cache_dir("sn00p"))
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def default_cases_dir() -> Path:
    """Where subjects live unless `cases_dir` is configured: Documents/sn00p (SN00P_HOME/cases in tests)."""
    override = os.environ.get("SN00P_HOME")
    return Path(override) / "cases" if override else Path(user_documents_dir()) / "sn00p"


def tools_dir() -> Path:
    directory = data_dir() / "tools"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def atomic_write(path: Path, payload: bytes) -> None:
    temp = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary_path = Path(temp.name)
    try:
        with temp:
            temp.write(payload)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def case_dir_for(target: Target, base: Path, now: datetime) -> Path:
    """Create and return a case directory reserved for this call."""
    folded = unicodedata.normalize("NFKD", target.value).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9._]+", "-", folded.lower()).strip(".-")[:40].rstrip(".-")
    slug = slug or "target"
    stem, separator, extension = slug.partition(".")
    if stem in _WINDOWS_RESERVED:
        slug = f"{stem}-t{separator}{extension}"[:40].rstrip(".-")

    prefix = f"{now:%Y%m%d-%H%M%S}"
    candidate = base / f"{prefix}-{slug}"
    counter = 2
    base.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            candidate.mkdir()
        except FileExistsError:
            suffix = f"-{counter}"
            candidate = base / f"{prefix}-{slug[:40 - len(suffix)].rstrip('.-')}{suffix}"
            counter += 1
        else:
            return candidate
