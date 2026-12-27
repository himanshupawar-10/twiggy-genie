"""One deployable app: the API, the MCP server at /mcp, and the built website."""

import hashlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from twiggy.commerce import api as commerce_api
from twiggy.commerce.errors import CommerceError
from twiggy.config import ROOT
from twiggy.genie import api as genie_api
from twiggy.mcp_server.server import build_mcp_app

logging.getLogger("httpx2").setLevel(logging.WARNING)  # one line per request would drown real problems

DIST = ROOT / "frontend" / "dist"


class McpEndpoint:
    """Passes requests to the MCP app: /mcp with its token check in front, and the pages apps use to sign in.

    The MCP app is built at startup because the SDK allows each one to be started only once.
    """

    app: Starlette

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.app(scope, receive, send)


mcp_endpoint = McpEndpoint()


@asynccontextmanager
async def lifespan(_: FastAPI):
    mcp_endpoint.app = build_mcp_app()
    async with mcp_endpoint.app.router.lifespan_context(mcp_endpoint.app):
        yield


app = FastAPI(title="Twiggy", lifespan=lifespan)
app.include_router(commerce_api.router)
app.include_router(genie_api.router)


@app.exception_handler(CommerceError)
def rule_said_no(_: Request, error: CommerceError) -> JSONResponse:
    status = {"TOO_MANY_REQUESTS": 429}.get(error.code, 404 if error.code.endswith("NOT_FOUND") else 422)
    return JSONResponse({"code": error.code, "detail": error.message}, status)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# Plain routes, not mounts, so each address is exact, with no redirect. Anything else under .well-known is a real 404,
# because an app looking for sign-in details must not get the website instead.
for path in ("/mcp", "/authorize", "/token", "/register", "/revoke", "/.well-known/{path:path}"):
    app.router.routes.append(Route(path, endpoint=mcp_endpoint))

if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def website(path: str) -> FileResponse:
        file = (DIST / path).resolve()
        if not (path and file.is_file() and file.is_relative_to(DIST.resolve())):
            file = DIST / "index.html"
        return FileResponse(file, headers={
            # The usual tag comes from the file's size and date. Our host gives every file the same date, and the page is
            # the same size after most updates, so browsers would keep an old page that points to scripts that are gone.
            "ETag": f'"{hashlib.sha256(file.read_bytes()).hexdigest()[:32]}"',
            # No other site may show ours in a frame, where it could trick someone into pressing Allow.
            "Content-Security-Policy": "frame-ancestors 'none'"})
