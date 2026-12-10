"""Browser mode: textual-serve, locked to this machine and to whoever has the launch link.

Any website open in the same browser can try to reach 127.0.0.1, so every request needs:
the right Host (blocks DNS rebinding), a same-origin Origin when one is sent (required for the
WebSocket), and the per-launch secret: in the link's ?token= once, then an HttpOnly,
SameSite=Strict cookie.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass

from aiohttp import web
from textual_serve.server import Server

WEB_HOST = "127.0.0.1"
COOKIE = "trawl_token"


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
        super().__init__(command, host=WEB_HOST, port=port, title="trawl")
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
                return web.Response(status=403, text="Open the link trawl printed in your terminal.\n")
            if verdict.set_cookie:
                response = web.HTTPFound("/")
                response.set_cookie(COOKIE, self.token, httponly=True, samesite="Strict", path="/")
                return response
            return await handler(request)

        app.middlewares.append(guard)
        return app
