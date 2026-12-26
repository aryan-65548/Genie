from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp

from app.config import get_settings

mcp = MCPServer("Twiggy Genie")

# Importing this module registers the typed tools on the server instance.
from app.mcp import tools as _tools  # noqa: E402, F401


def _transport_security() -> TransportSecuritySettings:
    settings = get_settings()
    allowed_hosts = {"localhost:*", "127.0.0.1:*", "testserver", settings.public_hostname}
    if settings.render_external_hostname:
        allowed_hosts.add(settings.render_external_hostname)
    allowed_origins = {"http://localhost:*", "http://127.0.0.1:*", "http://testserver"}
    if settings.frontend_origin:
        allowed_origins.add(settings.frontend_origin.rstrip("/"))
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=sorted(allowed_hosts),
        allowed_origins=sorted(allowed_origins),
    )


def create_mcp_transport() -> tuple[MCPServer, ASGIApp]:
    """Create an isolated server/manager for one ASGI application lifespan."""
    server = MCPServer("Twiggy Genie", tools=mcp._tool_manager.list_tools())
    transport_app = server.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,
        transport_security=_transport_security(),
    )
    return server, transport_app
