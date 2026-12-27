import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from main import app, lifespan


async def test_health_and_mcp_ping():
    async with lifespan(app):
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
            assert (await http.get("/api/health")).json() == {"status": "ok"}
            for mode in ("auto", "legacy"):
                async with Client(streamable_http_client("http://test/mcp", http_client=http), mode=mode) as client:
                    result = await client.call_tool("ping", {})
                    assert result.structured_content == {"result": "pong"}
