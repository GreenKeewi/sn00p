import json
import subprocess
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from sn00p.catalogue.framework import FRAMEWORK_URL
from sn00p.tools.manifest import BinaryInstall, PythonInstall, ToolManifest

with pytest.MonkeyPatch.context() as imports:
    imports.syspath_prepend(Path(__file__).resolve().parents[1])
    from scripts import check_drift


def manifest(install: BinaryInstall | PythonInstall, version: str = "1.0") -> ToolManifest:
    return ToolManifest(
        name="sample", author="Sample Maintainer", license="MIT", repo="https://github.com/example/sample",
        description="Sample tool", version=version, install=install, command=["{exe}", "{value}"],
        modes=[], output="stdout_text", output_file=None, parser="sample", platforms=["linux"],
        proxy="none", proxy_flag=None,
    )


def test_pypi_drift_uses_distribution_name_and_credits(respx_mock):
    respx_mock.get("https://pypi.org/pypi/sample-distribution/json").respond(json={"info": {"version": "2.0"}})
    tool = manifest(PythonInstall("sample-distribution[extra]", "sample"))

    with httpx.Client() as client:
        row, = check_drift.check_versions([tool], client)

    assert row.latest == "2.0"
    assert row.drifted
    table = check_drift.format_table([row])
    assert all(value in table for value in ("sample", "1.0", "2.0", "Sample Maintainer", "MIT", tool.repo))


@pytest.mark.parametrize("install", [BinaryInstall({}), PythonInstall(
    "sample @ git+https://github.com/example/sample@v1.0", "sample",
)])
def test_github_release_matches_equivalent_pinned_version(respx_mock, install):
    respx_mock.get("https://api.github.com/repos/example/sample/releases/latest").respond(json={"tag_name": "v1.0.0"})

    with httpx.Client() as client:
        row, = check_drift.check_versions([manifest(install)], client)

    assert row.latest == "v1.0.0"
    assert not row.drifted


def test_git_tag_fallback_when_repo_has_no_release(respx_mock):
    upstream = "https://api.github.com/repos/example/sample"
    respx_mock.get(f"{upstream}/releases/latest").respond(404)
    respx_mock.get(f"{upstream}/tags", params={"per_page": "1"}).respond(json=[{"name": "v2.0"}])
    tool = manifest(PythonInstall("git+https://github.com/example/sample@v1.0", "sample"))

    with httpx.Client() as client:
        row, = check_drift.check_versions([tool], client)

    assert row.latest == "v2.0"
    assert row.drifted


def test_failed_lookups_are_reported_and_other_tools_are_checked(respx_mock):
    respx_mock.get("https://api.github.com/repos/example/sample/releases/latest").respond(503)
    respx_mock.get("https://pypi.org/pypi/sample-distribution/json").respond(json={"info": {"version": "1.0"}})

    with httpx.Client() as client:
        failed, matched = check_drift.check_versions(
            [manifest(BinaryInstall({})), manifest(PythonInstall("sample-distribution", "sample"))], client
        )

    assert failed.latest is None and "503" in failed.error
    assert not failed.drifted
    assert matched.latest == "1.0" and not matched.drifted


def test_offline_skips_even_in_ci(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GH_TOKEN", "unused")
    monkeypatch.setattr(check_drift, "load_manifests", lambda: pytest.fail("offline touched the manifests"))
    monkeypatch.setattr(check_drift.httpx, "Client", lambda **_: pytest.fail("offline opened an HTTP client"))
    monkeypatch.setattr(check_drift, "update_issue", lambda _: pytest.fail("offline attempted to write an issue"))

    assert check_drift.main(["--offline"]) == 0
    assert "skipped" in capsys.readouterr().out


def test_refresh_snapshot_validates_and_replaces_only_changed_bytes(respx_mock, tmp_path):
    snapshot = tmp_path / "arf.snapshot.json"
    original = b'{"name":"OSINT Framework","children":[{"name":"Old","url":"https://example.com"}]}'
    updated = original.replace(b"Old", b"New")
    snapshot.write_bytes(original)
    route = respx_mock.get(FRAMEWORK_URL).respond(content=updated)

    with httpx.Client() as client:
        assert check_drift.refresh_snapshot(snapshot, client) is True
        assert (snapshot.parent / "arf.snapshot.date").read_text().strip()
        assert snapshot.read_bytes() == updated
        assert check_drift.refresh_snapshot(snapshot, client) is False
        route.respond(json={"name": "OSINT Framework", "children": []})
        with pytest.raises(ValueError, match="empty"):
            check_drift.refresh_snapshot(snapshot, client)

    assert snapshot.read_bytes() == updated


@pytest.mark.parametrize("existing, expected", [
    (None, [("create", "--title", "Upstream tool drift", "--body-file", "-")]),
    ("open", [("edit", "42", "--body-file", "-")]),
    ("closed", [("edit", "42", "--body-file", "-"), ("reopen", "42")]),
])
def test_drift_reuses_the_same_issue(monkeypatch, existing, expected):
    pages = [[{"title": "Other issue", "number": 41, "state": "open"}], []]
    if existing:
        pages[1].append({"title": "Upstream tool drift", "number": 42, "state": existing})
    mutations = []

    def gh(args, **kwargs):
        if args[1] == "api":
            return subprocess.CompletedProcess(args, 0, stdout=json.dumps(pages))
        mutations.append(tuple(args[2:]))
        if args[2] != "reopen":
            assert "| sample | 1.0 | 2.0 |" in kwargs["input"]
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(check_drift.subprocess, "run", gh)
    check_drift.update_issue([check_drift.VersionCheck(manifest(BinaryInstall({})), "2.0")])

    assert mutations == expected


@pytest.mark.parametrize("latest, should_report", [("2.0", True), ("1.0", False)])
def test_ci_retains_confirmed_drift_when_a_lookup_fails(monkeypatch, respx_mock, latest, should_report):
    respx_mock.get("https://api.github.com/repos/example/sample/releases/latest").respond(503)
    respx_mock.get("https://pypi.org/pypi/sample-distribution/json").respond(json={"info": {"version": latest}})
    failed = replace(manifest(BinaryInstall({})), name="unresolved-tool")
    python_tool = manifest(PythonInstall("sample-distribution", "sample"))
    monkeypatch.setattr(check_drift, "load_manifests", lambda: {failed.name: failed, python_tool.name: python_tool})
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GH_TOKEN", "unused")
    bodies = []

    def gh(args, **kwargs):
        if args[1] == "api":
            return subprocess.CompletedProcess(args, 0, stdout="[[]]")
        bodies.append(kwargs["input"])
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(check_drift.subprocess, "run", gh)

    assert check_drift.main([]) == 1
    if should_report:
        body, = bodies
        assert "| sample | 1.0 | 2.0 | drift |" in body
        assert "| unresolved-tool | 1.0 | unknown | lookup failed |" in body
    else:
        assert not bodies
