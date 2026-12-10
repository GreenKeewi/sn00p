"""Browser mode: textual-serve, locked to this machine and to whoever has the launch link.

Any website open in the same browser can try to reach 127.0.0.1, so every request needs:
the right Host (blocks DNS rebinding), a same-origin Origin when one is sent (required for the
WebSocket), and the per-launch secret: in the link's ?token= once, then an HttpOnly,
SameSite=Strict cookie.
"""

from __future__ import annotations

import asyncio
import atexit
import errno
import os
import secrets
import socket
import subprocess
import sys
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from textual_serve.server import Server

from sn00p.tools.runner import _kill_process_tree

WEB_HOST = "127.0.0.1"
COOKIE = "sn00p_token"


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    set_cookie: bool = False
    reason: str = ""


def check_request(
    *, host: str | None, origin: str | None, cookie: str | None, query_token: str | None,
    path: str, token: str, port: int,
) -> Verdict:
    local = {f"{WEB_HOST}:{port}", f"localhost:{port}"}
    if host not in local:
        return Verdict(False, reason="wrong host")
    if origin is not None and origin not in {f"http://{h}" for h in local}:
        return Verdict(False, reason="cross-site request")
    if path == "/ws" and origin is None:
        return Verdict(False, reason="missing origin")
    if cookie is not None and secrets.compare_digest(cookie, token):
        return Verdict(True)
    if path == "/" and query_token is not None and secrets.compare_digest(query_token, token):
        return Verdict(True, set_cookie=True)
    return Verdict(False, reason="missing token")


class LocalServer(Server):
    def __init__(self, command: str, port: int, token: str | None = None) -> None:
        super().__init__(command, host=WEB_HOST, port=port, title="sn00p")
        self.token = token or secrets.token_urlsafe(32)

    @property
    def launch_url(self) -> str:
        return f"http://{WEB_HOST}:{self.port}/?token={self.token}"

    async def _make_app(self) -> web.Application:
        app = await super()._make_app()

        @web.middleware
        async def guard(request: web.Request, handler):
            verdict = check_request(
                host=request.headers.get("Host"), origin=request.headers.get("Origin"),
                cookie=request.cookies.get(COOKIE), query_token=request.query.get("token"),
                path=request.path, token=self.token, port=self.port,
            )
            if not verdict.allowed:
                return web.Response(status=403, text="Open the link sn00p printed in your terminal.\n")
            if verdict.set_cookie:
                response = web.HTTPFound("/")
                response.set_cookie(COOKIE, self.token, httponly=True, samesite="Strict", path="/")
                return response
            return await handler(request)

        app.middlewares.append(guard)
        return app


def serve_local(command: str, port: int) -> None:
    with socket.socket() as listener:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # Keep the selected socket through startup so no other process can take its port.
        for candidate in range(port, 65536):
            try:
                listener.bind((WEB_HOST, candidate))
                break
            except OSError as error:
                if error.errno not in {errno.EADDRINUSE, 10048} and getattr(error, "winerror", None) != 10013:
                    raise
        else:
            raise OSError("No local port is available for the web workspace.")
        server = LocalServer(command, port=listener.getsockname()[1])
        server.initialize_logging()

        def ready(_message: str) -> None:
            print("Open this link on this computer:", flush=True)
            print(f"  {server.launch_url}", flush=True)
            print("Ctrl+C stops it.", flush=True)

        web.run_app(server._make_app(), sock=listener, print=ready, shutdown_timeout=2)


class WebWorkspace:
    """Own the local server subprocess and keep its launch URL out of the TUI."""

    def __init__(self) -> None:
        self.process: asyncio.subprocess.Process | None = None
        self.job = nullcontext()
        self.terminate_job = None
        self.drain: asyncio.Task | None = None
        self.stopping: asyncio.Task | None = None

    async def start(self, folder: Path) -> str:
        if os.name == "nt":
            group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
        else:
            group = {"start_new_session": True}
        self.process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "sn00p", "tui", "--web", "--subject", str(folder.absolute()),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **group,
        )
        if os.name == "nt":
            from sn00p.tools._windows_job import process_job

            self.job = process_job(self.process.pid)
        self.terminate_job = self.job.__enter__()
        atexit.register(self.kill_at_exit)
        try:
            launch = await asyncio.wait_for(self.read_launch_url(), timeout=10)
            self.drain = asyncio.create_task(self.drain_stdout(self.process))
            return launch
        except BaseException:
            await self.stop()
            raise

    async def read_launch_url(self) -> str:
        assert self.process is not None and self.process.stdout is not None
        while line := await self.process.stdout.readline():
            url = line.decode("utf-8", errors="replace").strip()
            if url.startswith(f"http://{WEB_HOST}:"):
                parts = urlsplit(url)
                if parts.hostname == WEB_HOST and parts.port and parts.path == "/" and parts.query.startswith("token="):
                    return url
        raise OSError("Web workspace stopped before it was ready.")

    async def drain_stdout(self, process: asyncio.subprocess.Process) -> None:
        assert process.stdout is not None
        while await process.stdout.read(4096):
            pass

    async def stop(self) -> None:
        process = self.process
        if process is None:
            return
        if self.stopping is None:
            self.stopping = asyncio.create_task(self.stop_process(process))
        await asyncio.shield(self.stopping)

    async def stop_process(self, process: asyncio.subprocess.Process) -> None:
        if os.name != "nt" and process.returncode is None and self.drain is not None:
            try:
                process.terminate()
                await asyncio.wait_for(process.wait(), timeout=5)
            except (asyncio.TimeoutError, ProcessLookupError):
                pass
        await _kill_process_tree(process, self.terminate_job)
        if self.drain is not None:
            await self.drain
        else:
            await self.drain_stdout(process)
        await process.wait()
        self.job.__exit__(None, None, None)
        self.process = None
        atexit.unregister(self.kill_at_exit)

    def kill_at_exit(self) -> None:
        # The app loop may already be closed, so don't await its process transport.
        if self.process is not None:
            try:
                asyncio.run(_kill_process_tree(self.process, self.terminate_job))
            finally:
                self.job.__exit__(None, None, None)
