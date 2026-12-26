from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api import router
from app.config import get_settings, require_private_jwt_secret
from app.db import engine, get_db
from app.mcp.auth import MCPBearerAuthMiddleware
from app.mcp.oauth import oauth_routes, resource_metadata_url
from app.mcp.server import create_mcp_transport
from app.web import RequestMiddleware, WebApp, configure_logging

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "dist"


class MCPExactPathMiddleware:
    """Route the public /mcp URL to the mounted ASGI app without a redirect."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") == "/mcp":
            scope = {**scope, "path": "/mcp/"}
        await self.app(scope, receive, send)


def create_app() -> FastAPI:
    settings = get_settings()
    require_private_jwt_secret(settings)
    configure_logging()
    mcp_server, transport_app = create_mcp_transport()

    @asynccontextmanager
    async def app_lifespan(app: FastAPI) -> AsyncIterator[None]:
        del app
        async with mcp_server.session_manager.run():
            yield
        engine.dispose()

    app = FastAPI(
        title="Twiggy Genie API",
        version="0.1.0",
        description="User scoped restaurant, cart, and ordering API.",
        lifespan=app_lifespan,
    )
    app.include_router(router)

    # Uptime monitors often send HEAD.
    @app.head("/health", include_in_schema=False)
    @app.get("/health", tags=["system"])
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/ready", tags=["system"])
    def ready(db: Session = Depends(get_db)) -> dict:
        """Whether requests can be served. /health stays independent, so a database blip never restarts the app."""
        try:
            db.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            raise HTTPException(503, detail="Database unavailable") from exc
        return {"status": "ready"}

    app.router.routes.extend(oauth_routes())
    app.mount("/mcp", MCPBearerAuthMiddleware(transport_app, resource_metadata_url()))
    app.add_middleware(MCPExactPathMiddleware)
    # Event streams are left alone, so chat still arrives word by word.
    app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)
    app.add_middleware(RequestMiddleware, https=settings.cookie_secure)
    # The built web app, served last so it never hides an API route.
    if FRONTEND.is_dir():
        app.mount("/", WebApp(directory=FRONTEND, html=True))
    return app


app = create_app()
