"""The Twiggy MCP server, served at /mcp."""

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

mcp = MCPServer("Twiggy", version="0.1.0")


@mcp.tool()
def ping() -> str:
    """Check that the Twiggy MCP server is reachable."""
    return "pong"


# Stateless + plain JSON: every request stands alone, so any server instance can answer it.
# Host checking protects local servers from malicious web pages; this one is public by design
# and every real tool needs a bearer token.
mcp_app = mcp.streamable_http_app(
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)
