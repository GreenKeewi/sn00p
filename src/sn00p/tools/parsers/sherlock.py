from __future__ import annotations

import csv
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from sn00p.models import Finding, finding_id

if TYPE_CHECKING:
    from pathlib import Path

    from sn00p.tools.parsers import ParseContext

# Sherlock 0.16.2 writes `<username>.csv` into its working directory (sn00p's
# isolated raw dir). Only rows with `exists == Claimed` are accounts.
_REQUIRED = {"name", "url_user", "exists"}


def _profile_url(value: str | None) -> str | None:
    url = (value or "").strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme in ("http", "https") and parts.hostname:
        return url
    return None


def parse_sherlock(ctx: ParseContext) -> list[Finding]:
    # One CSV per searched username; a `{?}` username expands to several.
    findings: dict[str, Finding] = {}
    for path in sorted(ctx.out_dir.glob("*.csv")):
        try:
            _read_csv(path, findings)
        except csv.Error as error:  # e.g. NUL bytes, which Python 3.10's csv rejects
            raise ValueError(f"{path.name}: not a Sherlock CSV ({error})") from error
    return list(findings.values())


def _read_csv(path: Path, findings: dict[str, Finding]) -> None:
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames:
            return
        missing = _REQUIRED - set(reader.fieldnames)
        if missing:
            raise ValueError(f"{path.name}: not a Sherlock CSV (missing {', '.join(sorted(missing))})")
        for row in reader:
            if (row.get("exists") or "").strip() != "Claimed":
                continue
            url = _profile_url(row.get("url_user"))
            if url is None:
                continue
            site = (row.get("name") or "").strip()
            finding = Finding(
                kind="account",
                value=url,
                url=url,
                confidence=0.5,
                sources=["sherlock"],
                raw_ref=str(path),
                id=finding_id("account", url),
                attributes={"site": [site]} if site else {},
            )
            findings.setdefault(finding.id, finding)
