"""Compare manifest pins with public upstream versions."""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from packaging.requirements import Requirement
from packaging.version import InvalidVersion, Version

from trawl.catalogue.framework import FRAMEWORK_URL, _decode
from trawl.paths import atomic_write
from trawl.tools.manifest import PythonInstall, ToolManifest, load_manifests

SNAPSHOT = Path(__file__).resolve().parents[1] / "src/trawl/catalogue/data/arf.snapshot.json"
ISSUE_TITLE = "Upstream tool drift"


@dataclass(frozen=True)
class VersionCheck:
    tool: ToolManifest
    latest: str | None
    error: str | None = None

    @property
    def drifted(self) -> bool:
        if self.latest is None:
            return False
        try:
            return Version(self.latest) != Version(self.tool.version)
        except InvalidVersion:
            return self.latest != self.tool.version


def _github_version(repo: str, client: httpx.Client) -> str:
    parsed = urlsplit(repo)
    parts = parsed.path.strip("/").removesuffix(".git").split("/")
    if parsed.hostname != "github.com" or len(parts) != 2 or not all(parts):
        raise ValueError("expected a GitHub repository URL")
    endpoint = f"https://api.github.com/repos/{'/'.join(parts)}"
    release = client.get(f"{endpoint}/releases/latest")
    if release.status_code != 404:
        return release.raise_for_status().json()["tag_name"]

    tags = client.get(f"{endpoint}/tags", params={"per_page": 1}).raise_for_status().json()
    if not tags:
        raise ValueError("upstream publishes no releases or tags")
    return tags[0]["name"]


def _latest_version(tool: ToolManifest, client: httpx.Client) -> str:
    if isinstance(tool.install, PythonInstall):
        package = tool.install.package
        if not package.startswith("git+"):
            requirement = Requirement(package)
            if requirement.url is None:
                response = client.get(f"https://pypi.org/pypi/{requirement.name}/json")
                return response.raise_for_status().json()["info"]["version"]
            if not requirement.url.startswith("git+"):
                raise ValueError("unsupported direct Python package URL")
    return _github_version(tool.repo, client)


def check_versions(tools: Iterable[ToolManifest], client: httpx.Client) -> list[VersionCheck]:
    checks = []
    for tool in tools:
        try:
            latest = _latest_version(tool, client)
            if not isinstance(latest, str) or not latest.strip():
                raise ValueError("upstream response is missing a version")
            checks.append(VersionCheck(tool, latest))
        except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as error:
            checks.append(VersionCheck(tool, None, str(error)))
    return checks


def format_table(checks: Iterable[VersionCheck]) -> str:
    lines = [
        "| Tool | Pinned | Upstream | Status | Author | License | Repository |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for check in checks:
        tool = check.tool
        status = "lookup failed" if check.error else "drift" if check.drifted else "current"
        cells = (tool.name, tool.version, check.latest or "unknown", status, tool.author, tool.license, tool.repo)
        escaped = [escape(" ".join(cell.split()), quote=False).replace("|", r"\|") for cell in cells]
        lines.append("| " + " | ".join(escaped) + " |")
    return "\n".join(lines)


def update_issue(checks: Sequence[VersionCheck]) -> None:
    drift = [check for check in checks if check.drifted]
    unresolved = [check for check in checks if check.error is not None]
    if unresolved and not drift:
        return
    response = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", "repos/{owner}/{repo}/issues?state=all&per_page=100"],
        capture_output=True, encoding="utf-8", check=True,
    )
    matching = [
        issue for page in json.loads(response.stdout) for issue in page
        if issue["title"] == ISSUE_TITLE and "pull_request" not in issue
    ]
    issue = next((item for item in matching if item["state"] == "open"), None)
    if issue is None and drift and matching:
        issue = matching[0]
    if issue is None and not drift:
        return

    if issue is None:
        command = ["create", "--title", ISSUE_TITLE]
    else:
        command = ["edit", str(issue["number"])]
    body = format_table([*drift, *unresolved]) if drift else "All manifest pins match upstream."
    if unresolved:
        body = "Some upstream lookups failed. The drift list may be incomplete.\n\n" + body
    subprocess.run(["gh", "issue", *command, "--body-file", "-"], input=body + "\n", encoding="utf-8", check=True)
    if issue is not None and issue["state"] == "closed":
        subprocess.run(["gh", "issue", "reopen", str(issue["number"])], check=True)


def refresh_snapshot(snapshot: Path, client: httpx.Client) -> bool:
    payload = client.get(FRAMEWORK_URL).raise_for_status().content
    _decode(payload)
    if snapshot.read_bytes() == payload:
        return False
    atomic_write(snapshot, payload)
    # The offline notice reads this date; keep it in step with the snapshot.
    stamp = snapshot.with_name("arf.snapshot.date")
    atomic_write(stamp, (datetime.now(timezone.utc).date().isoformat() + "\n").encode())
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Skip all upstream lookups.")
    if parser.parse_args(argv).offline:
        print("Upstream drift check skipped (offline).")
        return 0

    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        checks = check_versions(load_manifests().values(), client)
    print(format_table(checks))
    errors = [check for check in checks if check.error is not None]
    for check in errors:
        print(f"{check.tool.name}: {check.error}", file=sys.stderr)
    if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GH_TOKEN"):
        update_issue(checks)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
