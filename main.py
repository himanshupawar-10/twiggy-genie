"""One deployable app: the API, the MCP server at /mcp, and the built website."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from twiggy.commerce import api as commerce_api
from twiggy.commerce.errors import CommerceError
from twiggy.config import ROOT
from twiggy.mcp_server.server import mcp, mcp_app

DIST = ROOT / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI):
    # A mounted app's own lifespan never runs, so the MCP session manager is started here.
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy", lifespan=lifespan)
app.include_router(commerce_api.router)


@app.exception_handler(CommerceError)
def rule_said_no(_: Request, error: CommerceError) -> JSONResponse:
    status = {"TOO_MANY_REQUESTS": 429}.get(error.code, 404 if error.code.endswith("NOT_FOUND") else 422)
    return JSONResponse({"code": error.code, "detail": error.message}, status)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# The SDK's own route, added directly so the endpoint is exactly /mcp with no redirect.
app.router.routes.extend(mcp_app.routes)

if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def website(path: str) -> FileResponse:
        file = (DIST / path).resolve()
        if path and file.is_file() and file.is_relative_to(DIST.resolve()):
            return FileResponse(file)
        return FileResponse(DIST / "index.html")
