import asyncio
import os
import signal
import subprocess
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from importlib import import_module
from pathlib import Path
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

from sn00p.config import get_api_key
from sn00p.models import Finding, Target, ToolStatus
from sn00p.platform import current_platform
from sn00p.proxy import ProxySettings, apply_proxy
from sn00p.tools.installer import _name, executable_for, is_installed, is_supported
from sn00p.tools.manifest import ToolManifest, ToolMode

_OUTPUT_LIMIT = 20 * 1024 * 1024
_TRUNCATED = "\n…[truncated by sn00p]\n".encode()


@dataclass(frozen=True)
class RunOptions:
    active: bool
    only: set[str] | None
    skip: set[str]
    proxy: ProxySettings
    concurrency: int
    out_dir: Path


@dataclass
class PlannedRun:
    manifest: ToolManifest
    mode: ToolMode
    argv: list[str]
    env: dict[str, str]
    _target: Target | None = field(default=None, init=False, repr=False, compare=False)


@dataclass
class RunHandle:
    findings: list[Finding]
    statuses: list[ToolStatus]


@dataclass(frozen=True)
class RunEvent:
    tool: str
    phase: Literal["start", "done"]
    status: ToolStatus | None
    mode: str = "default"
    total: int | None = None
    new_findings: int | None = None


def _raw_dir(opts: RunOptions, manifest: ToolManifest, mode: ToolMode) -> Path:
    tool = _name(manifest.name)
    item = tool if mode.name == "default" else f"{tool}-{_name(mode.name)}"
    return opts.out_dir.absolute() / "raw" / item


def _mode_targets(m: ToolManifest, target: Target, active: bool) -> list[tuple[ToolMode, Target]]:
    if target.kind == "file":
        target = replace(target, value=str(Path(target.value).absolute()))
    modes = m.modes_for(target.kind, active)
    runs = [(mode, target) for mode in modes]
    if target.kind == "url":
        try:
            host = urlsplit(target.value).hostname
        except ValueError:
            host = None
        if host:
            domain = replace(target, kind="domain", value=host)
            runs.extend((mode, domain) for mode in m.modes_for("domain", active) if mode not in modes)
    return runs


def plan_run(
    target: Target, manifests: dict[str, ToolManifest], opts: RunOptions,
) -> tuple[list[PlannedRun], list[ToolStatus]]:
    planned: list[PlannedRun] = []
    statuses: list[ToolStatus] = []
    for manifest in manifests.values():
        name = manifest.name
        runs = _mode_targets(manifest, target, opts.active)
        if not runs:
            continue
        if (opts.only is not None and name not in opts.only) or name in opts.skip:
            statuses.append(ToolStatus(name, "skipped", "filtered by --only or --skip", 0))
            continue
        if not is_supported(manifest):
            try:
                platform = current_platform()
            except ValueError:
                platform = "this platform"
            statuses.append(ToolStatus(name, "unavailable", f"unavailable on {platform}", 0))
            continue
        # Some tools try to pip-upgrade themselves; never let that touch a global Python.
        base_env = {**os.environ, "PIP_REQUIRE_VIRTUALENV": "1", "PIP_NO_INPUT": "1"}
        proxied = apply_proxy(manifest, [], base_env, opts.proxy)
        if proxied is None:
            statuses.append(ToolStatus(name, "skipped", "skipped: can't be proxied", 0))
            continue
        if not is_installed(manifest):
            statuses.append(ToolStatus(name, "skipped", f"not installed: run sn00p tools install {name}", 0))
            continue
        proxy_args, env = proxied
        if manifest.api_key:
            key = get_api_key(manifest.api_key)
            if not key:
                statuses.append(ToolStatus(name, "skipped", f"needs {manifest.api_key}", 0))
                continue
            env[manifest.api_key] = key
        for mode, mode_target in runs:
            try:
                fields = {
                    "exe": str(executable_for(manifest)),
                    "value": mode_target.value,
                    "out_dir": str(_raw_dir(opts, manifest, mode)),
                    "proxy": opts.proxy.url or "",
                }
                argv = [token.format_map(fields) for token in (*manifest.command, *mode.args)]
            except (IndexError, KeyError, ValueError):
                statuses.append(ToolStatus(name, "failed", "invalid command template", 0))
                continue
            run = PlannedRun(manifest, mode, [*argv, *proxy_args], env.copy())
            run._target = mode_target
            planned.append(run)
    return planned, statuses


async def _kill_process_tree(
    process: asyncio.subprocess.Process, terminate_job: Callable[[], bool] | None,
) -> None:
    try:
        if os.name == "nt":
            taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/taskkill.exe"
            try:
                killer = await asyncio.create_subprocess_exec(
                    str(taskkill), "/T", "/F", "/PID", str(process.pid),
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                killed = await killer.wait() == 0
            except OSError:
                killed = False
            if terminate_job:
                killed = terminate_job() or killed
            if not killed and process.returncode is None:
                process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


async def _drain(stream: asyncio.StreamReader, path: Path, *, keep_tail: bool = False) -> tuple[bool, bytes]:
    remaining = _OUTPUT_LIMIT
    truncated = False
    tail = b""
    with path.open("wb") as output:
        while chunk := await stream.read(64 * 1024):
            stored = chunk[:remaining]
            output.write(stored)
            remaining -= len(stored)
            truncated |= len(stored) < len(chunk)
            if keep_tail:
                tail = (tail + chunk)[-4096:]
        if truncated:
            output.write(_TRUNCATED)
    return truncated, tail


def _parse_findings(run: PlannedRun, raw_dir: Path, code: int) -> list[Finding]:
    # Task 10 supplies the parser package and registry.
    try:
        parsers = import_module("sn00p.tools.parsers")
    except ModuleNotFoundError as error:
        if error.name == "sn00p.tools.parsers":
            return []
        raise
    context = parsers.ParseContext(
        target=run._target,
        stdout_path=raw_dir / "stdout.txt",
        stderr_path=raw_dir / "stderr.txt",
        out_dir=raw_dir,
        exit_code=code,
    )
    return parsers.parse(run.manifest.parser, context).findings


async def _capture(
    process: asyncio.subprocess.Process, raw_dir: Path, timeout: int, stop: asyncio.Event,
    on_start: Callable[[], None], terminate_job: Callable[[], bool] | None,
) -> tuple[Literal["timeout", "interrupted"] | None, bool, bytes]:
    assert process.stdout is not None and process.stderr is not None
    io = asyncio.gather(
        _drain(process.stdout, raw_dir / "stdout.txt"),
        _drain(process.stderr, raw_dir / "stderr.txt", keep_tail=True),
        process.wait(),
    )
    stopping = asyncio.create_task(stop.wait())
    state = None
    try:
        on_start()
        done, _ = await asyncio.wait((io, stopping), timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        if io not in done:
            state = "interrupted" if stop.is_set() else "timeout"
            await _kill_process_tree(process, terminate_job)
        (out_cut, _), (err_cut, tail), _ = await asyncio.shield(io)
        return state, out_cut or err_cut, tail
    except BaseException:
        await _kill_process_tree(process, terminate_job)
        await asyncio.gather(io, return_exceptions=True)
        raise
    finally:
        stopping.cancel()
        await asyncio.gather(stopping, return_exceptions=True)


def _stderr_message(tail: bytes, run: PlannedRun, proxy: ProxySettings, code: int) -> str:
    stderr = tail.decode("utf-8", errors="replace")
    for secret in (run.env.get(run.manifest.api_key or ""), proxy.url):
        if secret:
            stderr = stderr.replace(secret, "****")
    lines = stderr.rstrip().splitlines()
    return lines[-1] if lines else f"exit code {code}"


async def _execute(
    run: PlannedRun, opts: RunOptions, handle: RunHandle, stop: asyncio.Event, on_event: Callable[[RunEvent], None],
) -> ToolStatus:
    started = monotonic()
    name = run.manifest.name
    if stop.is_set():
        return ToolStatus(name, "interrupted", "interrupted", 0)
    try:
        raw_dir = _raw_dir(opts, run.manifest, run.mode)
        raw_dir.mkdir(parents=True)
        if os.name == "nt":
            from sn00p.tools._windows_job import process_job

            group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        else:
            group = {"start_new_session": True}
        process = await asyncio.create_subprocess_exec(
            *run.argv, env=run.env, cwd=raw_dir, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, **group,
        )
        job = process_job(process.pid) if os.name == "nt" else nullcontext()
        with job as terminate_job:
            stopped, truncated, tail = await _capture(
                process, raw_dir, run.manifest.timeout_s, stop,
                lambda: on_event(RunEvent(name, "start", None, mode=run.mode.name)), terminate_job,
            )
    except (OSError, ValueError):
        return ToolStatus(name, "failed", "could not start or capture tool", monotonic() - started)

    if stopped:
        state = stopped
        message = "interrupted" if state == "interrupted" else f"timed out after {run.manifest.timeout_s}s"
    else:
        code = process.returncode
        assert code is not None
        if name.casefold() == "holehe" and b"httpx.ConnectError" in tail:
            state, message = "failed", "holehe needs network access to PyPI at start (upstream issue #333)"
        else:
            try:
                findings = _parse_findings(run, raw_dir, code)
            except Exception:
                state, message = "failed", "parser error"
            else:
                handle.findings.extend(findings)
                if code in run.manifest.success_exit_codes:
                    state, message = "ok", ""
                else:
                    state = "partial" if findings else "failed"
                    message = _stderr_message(tail, run, opts.proxy, code)

    if truncated:
        message = f"{message} (output truncated)" if message else "output truncated"
    if run.mode.name != "default":
        message = f"{run.mode.name}: {message}" if message else run.mode.name
    return ToolStatus(name, state, message, monotonic() - started)


async def run_tools(
    planned: list[PlannedRun], opts: RunOptions, handle: RunHandle, on_event: Callable[[RunEvent], None],
) -> None:
    if opts.concurrency < 1:
        raise ValueError("concurrency must be positive")
    slots = asyncio.Semaphore(opts.concurrency)
    stop = asyncio.Event()

    async def run_one(run: PlannedRun) -> None:
        async with slots:
            status = await _execute(run, opts, handle, stop, on_event)
            handle.statuses.append(status)
            on_event(RunEvent(status.tool, "done", status, mode=run.mode.name))

    workers = asyncio.gather(*(run_one(run) for run in planned), return_exceptions=True)
    try:
        results = await asyncio.shield(workers)
    except asyncio.CancelledError:
        # Let the workers finish spawning and kill their children before unwinding.
        stop.set()
        while not workers.done():
            try:
                await asyncio.shield(workers)
            except asyncio.CancelledError:
                continue
        raise
    for result in results:
        if isinstance(result, BaseException):
            raise result
