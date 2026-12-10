import asyncio
import json
import os
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from trawl.models import Finding, Target, ToolStatus
from trawl.proxy import ProxySettings
from trawl.tools import runner
from trawl.tools.manifest import load_manifests

FIXTURES = Path(__file__).parents[1] / "fixtures"
SCRIPTS = FIXTURES / "fake_tools"


@pytest.fixture
def manifest(tmp_path, monkeypatch):
    monkeypatch.setenv("TRAWL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(runner, "executable_for", lambda _: Path(sys.executable))
    monkeypatch.setattr(runner, "is_installed", lambda _: True)
    manifest_dir = tmp_path / "manifests"
    manifest_dir.mkdir()
    (manifest_dir / "tool.yaml").write_bytes((FIXTURES / "manifests/good.yaml").read_bytes())
    manifest = load_manifests(manifest_dir)["Sample Utility"]
    _fake_parser(monkeypatch, lambda *_: SimpleNamespace(findings=[]))
    return replace(manifest, name="fake", parser="sample_parser")


@pytest.fixture
def options(tmp_path):
    return runner.RunOptions(False, None, set(), ProxySettings(None), 2, tmp_path / "case")


def _plan(manifest, opts, target=None):
    return runner.plan_run(target or Target("domain", "example.test", "example.test"), {manifest.name: manifest}, opts)


def _script(manifest, name, target="{value}", *more_args):
    return replace(manifest, command=["{exe}", str(SCRIPTS / name), target, *more_args])


def _run(planned, opts, on_event=lambda _: None):
    handle = runner.RunHandle([], [])
    asyncio.run(asyncio.wait_for(runner.run_tools(planned, opts, handle, on_event), timeout=15))
    return handle


def test_plan_passive_only_by_default(manifest, options):
    planned, statuses = _plan(manifest, options)

    assert not statuses
    assert [plan.mode.name for plan in planned] == ["default"]
    assert planned[0].argv == [sys.executable, "--query", "example.test"]


def test_plan_active_adds_active_modes(manifest, options):
    planned, statuses = _plan(manifest, replace(options, active=True))

    assert not statuses
    assert [plan.mode.name for plan in planned] == ["default", "extended"]
    assert planned[1].argv[-1] == "--extended"


@pytest.mark.parametrize("filters", [{"only": {"other"}}, {"skip": {"fake"}}])
def test_plan_marks_filtered_tools_skipped(manifest, options, filters):
    planned, statuses = _plan(manifest, replace(options, **filters))

    assert not planned and [status.state for status in statuses] == ["skipped"]


def test_plan_skips_uninstalled_with_hint(manifest, options, monkeypatch):
    monkeypatch.setattr(runner, "is_installed", lambda _: False)
    planned, statuses = _plan(manifest, options)

    assert not planned
    assert statuses == [ToolStatus("fake", "skipped", "not installed: run trawl tools install fake", 0)]


def test_plan_proxy_fail_closed(manifest, options):
    planned, statuses = _plan(
        replace(manifest, proxy="none"),
        replace(options, proxy=ProxySettings("http://127.0.0.1:8080")),
    )

    assert not planned and [status.message for status in statuses] == ["skipped: can't be proxied"]


def test_plan_uses_proxy_and_key_in_subprocess_arguments_and_environment(manifest, options, monkeypatch):
    monkeypatch.setattr(runner, "get_api_key", lambda _: "test-secret")
    monkeypatch.setenv("NO_PROXY", "*")
    planned, statuses = _plan(
        replace(manifest, api_key="SERVICE_KEY"),
        replace(options, proxy=ProxySettings("http://127.0.0.1:8080")),
    )

    assert not statuses
    assert planned[0].argv[-2:] == ["--proxy", "http://127.0.0.1:8080"]
    assert planned[0].env["SERVICE_KEY"] == "test-secret"
    assert "NO_PROXY" not in planned[0].env


def test_plan_missing_api_key_skipped(manifest, options, monkeypatch):
    monkeypatch.setattr(runner, "get_api_key", lambda _: None)
    planned, statuses = _plan(replace(manifest, api_key="EXAMPLE_KEY"), options)

    assert not planned
    assert [status.message for status in statuses] == ["needs EXAMPLE_KEY"]


def test_plan_url_includes_domain_mode_with_hostname(manifest, options):
    planned, statuses = _plan(manifest, options, Target("url", "https://example.test/segment", "url"))

    assert not statuses
    assert planned[0].argv[-1] == "example.test"


def test_plan_file_arguments_are_absolute_before_changing_cwd(manifest, options, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    mode = replace(manifest.modes[0], target_kinds=["file"])
    manifest = replace(manifest, modes=[mode])
    target = Target("file", "files/image.jpg", "files/image.jpg")
    planned, statuses = _plan(manifest, options, target)

    assert not statuses
    assert planned[0].argv[-1] == str(tmp_path / "files/image.jpg")


def test_runs_concurrently_respects_semaphore(manifest, options):
    manifests = {
        str(i): replace(_script(manifest, "sleep_forever.py", "0.3"), name=f"fake-{i}")
        for i in range(4)
    }
    planned, _ = runner.plan_run(Target("domain", "example.test", "example.test"), manifests, options)
    running, counts = set(), []

    def on_event(event):
        if event.phase == "start":
            assert event.status is None
            running.add(event.tool)
        else:
            assert event.status.state == "ok"
            running.remove(event.tool)
        counts.append(len(running))

    handle = _run(planned, options, on_event)

    assert max(counts) == 2
    assert counts[-1] == 0
    assert len(handle.statuses) == 4


def test_tool_cwd_is_isolated_raw_dir(manifest, options, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    opts = replace(options, active=True)
    manifest = _script(manifest, "ok_json.py")
    value = "{literal} with spaces"
    planned, _ = _plan(manifest, opts, Target("domain", value, value))

    handle = _run(planned, opts)

    assert all(status.state == "ok" for status in handle.statuses)
    for name in ("fake", "fake-extended"):
        raw = opts.out_dir / "raw" / name
        assert (raw / "received.txt").read_text(encoding="utf-8") == value
        assert json.loads((raw / "stdout.txt").read_text(encoding="utf-8")) == {"value": value}
    assert not (tmp_path / "received.txt").exists()


@pytest.fixture
def process_guard(tmp_path):
    yield
    for file in tmp_path.rglob("pids.json"):
        try:
            pids = json.loads(file.read_text(encoding="utf-8"))
        except ValueError:
            continue
        for pid in reversed(pids):
            try:
                process = psutil.Process(pid)
                if process.status() != psutil.STATUS_ZOMBIE:
                    process.kill()
                    process.wait(timeout=5)
            except psutil.NoSuchProcess:
                pass


def _assert_dead(pid_file):
    for pid in json.loads(pid_file.read_text(encoding="utf-8")):
        try:
            process = psutil.Process(pid)
            if os.name != "nt" and process.status() == psutil.STATUS_ZOMBIE:
                continue
            process.wait(timeout=5)
        except psutil.NoSuchProcess:
            pass
        if os.name == "nt":
            assert not psutil.pid_exists(pid)


def test_timeout_kills_process_tree(manifest, options, process_guard):
    manifest = replace(_script(manifest, "spawn_child_and_sleep.py"), timeout_s=1)
    planned, _ = _plan(manifest, options)

    handle = _run(planned, options)

    assert [status.state for status in handle.statuses] == ["timeout"]
    _assert_dead(options.out_dir / "raw/fake/pids.json")


def test_timeout_kills_descendant_holding_pipes_after_parent_exit(manifest, options, process_guard):
    manifest = replace(_script(manifest, "spawn_child_and_sleep.py", "exit-parent"), timeout_s=2)
    planned, _ = _plan(manifest, options)
    pid_file = options.out_dir / "raw/fake/pids.json"
    handle = runner.RunHandle([], [])

    async def run():
        # Force fixture cleanup before joining if the failed implementation stalls on the pipes.
        task = asyncio.create_task(runner.run_tools(planned, options, handle, lambda _: None))
        done, _ = await asyncio.wait([task], timeout=5)
        if not done:
            _, child_pid = json.loads(pid_file.read_text(encoding="utf-8"))
            psutil.Process(child_pid).kill()
        await task
        assert done, "runner stalled on pipes inherited from the exited parent"

    asyncio.run(run())

    assert [status.state for status in handle.statuses] == ["timeout"]
    _assert_dead(pid_file)


def test_holehe_startup_connect_error_is_reported(manifest, options):
    manifest = replace(
        manifest,
        name="holehe",
        command=["{exe}", "-c", "import sys; sys.stderr.write('httpx.ConnectError: offline\\n'); sys.exit(1)", "{value}"],
        success_exit_codes=[0, 1],
    )
    planned, _ = _plan(manifest, options)

    status = _run(planned, options).statuses[0]

    assert status.state == "failed"
    assert status.message == "holehe needs network access to PyPI at start (upstream issue #333)"


def test_flood_output_capped(manifest, options):
    planned, _ = _plan(replace(_script(manifest, "flood.py"), timeout_s=10), options)

    handle = _run(planned, options)

    assert [status.state for status in handle.statuses] == ["ok"]
    assert "truncated" in handle.statuses[0].message
    for filename in ("stdout.txt", "stderr.txt"):
        payload = (options.out_dir / "raw/fake" / filename).read_bytes()
        marker = "\n…[truncated by trawl]\n".encode()
        assert len(payload) == 20 * 1024 * 1024 + len(marker)
        assert payload.endswith(marker)


def test_nonzero_exit_failed_with_stderr_tail(manifest, options):
    planned, _ = _plan(_script(manifest, "exit_1.py"), options)

    handle = _run(planned, options)

    assert [status.state for status in handle.statuses] == ["failed"]
    assert [status.message for status in handle.statuses] == ["final error"]


def test_manifest_success_exit_codes(manifest, options):
    planned, _ = _plan(replace(_script(manifest, "exit_1.py"), success_exit_codes=[0, 1]), options)

    assert [status.state for status in _run(planned, options).statuses] == ["ok"]


def _fake_parser(monkeypatch, parse):
    monkeypatch.setitem(sys.modules, "trawl.tools.parsers", SimpleNamespace(
        REGISTRY={"sample_parser": parse},
        ParseContext=lambda **kwargs: SimpleNamespace(**kwargs), parse=parse,
    ))


def test_nonzero_exit_with_findings_is_partial(manifest, options, monkeypatch):
    def parse(parser_id, ctx):
        assert parser_id == "sample_parser"
        assert ctx.target.value == "example.test"
        assert ctx.stdout_path == ctx.out_dir / "stdout.txt"
        assert ctx.stderr_path == ctx.out_dir / "stderr.txt"
        assert ctx.exit_code == 1
        return SimpleNamespace(findings=[Finding("domain", "example.test", None, 1, ["fake"], None)])

    _fake_parser(monkeypatch, parse)
    planned, _ = _plan(_script(manifest, "exit_1.py"), options)

    handle = _run(planned, options)

    assert [status.state for status in handle.statuses] == ["partial"]
    assert [finding.value for finding in handle.findings] == ["example.test"]


def test_parser_exception_is_failed_not_crash(manifest, options, monkeypatch):
    def parse(parser_id, ctx):
        raise ValueError("malformed data")

    _fake_parser(monkeypatch, parse)
    planned, _ = _plan(_script(manifest, "ok_json.py"), options)

    handle = _run(planned, options)

    assert [status.state for status in handle.statuses] == ["failed"]
    assert [status.message for status in handle.statuses] == ["parser error"]
    assert (options.out_dir / "raw/fake/stdout.txt").is_file()


def test_cancel_marks_interrupted_and_kills(manifest, options, process_guard):
    options = replace(options, concurrency=1)
    running = _script(manifest, "spawn_child_and_sleep.py")
    queued = replace(_script(manifest, "ok_json.py"), name="queued")
    planned, _ = runner.plan_run(Target("domain", "example.test", "example.test"),
                                 {"fake": running, "queued": queued}, options)
    pid_file = options.out_dir / "raw/fake/pids.json"
    handle = runner.RunHandle([], [ToolStatus("prior", "ok", "", 0)])
    events = []

    async def cancel():
        task = asyncio.create_task(runner.run_tools(planned, options, handle, events.append))
        try:
            deadline = asyncio.get_running_loop().time() + 5
            while not pid_file.is_file() or not pid_file.stat().st_size:
                assert asyncio.get_running_loop().time() < deadline
                await asyncio.sleep(0.02)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, timeout=10)

    asyncio.run(cancel())

    _assert_dead(pid_file)
    assert {status.tool: status.state for status in handle.statuses} == {
        "prior": "ok", "fake": "interrupted", "queued": "interrupted",
    }
    assert [(event.tool, event.phase) for event in events] == [
        ("fake", "start"), ("fake", "done"), ("queued", "done"),
    ]
    assert not (options.out_dir / "raw/queued").exists()


def test_tools_cannot_pip_install_into_a_global_python(tmp_path, monkeypatch):
    from trawl.tools import runner as runner_module
    from trawl.tools.manifest import load_manifests as load
    manifest = load()["holehe"]
    monkeypatch.setattr(runner_module, "is_installed", lambda m: True)
    monkeypatch.setattr(runner_module, "executable_for", lambda m: tmp_path / "holehe")
    from trawl.models import Target
    from trawl.proxy import ProxySettings
    opts = runner_module.RunOptions(False, None, set(), ProxySettings(None), 1, tmp_path)
    planned, _ = runner_module.plan_run(Target("email", "a@b.co", "a@b.co"), {"holehe": manifest}, opts)
    assert planned[0].env["PIP_REQUIRE_VIRTUALENV"] == "1"
