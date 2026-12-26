from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Optional

from anyio import to_thread
from fastapi import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.auth import decode_token
from app.db import SessionLocal
from app.models import User

_current_user_id: ContextVar[Optional[str]] = ContextVar("twiggy_mcp_user_id", default=None)


def current_mcp_user_id() -> str:
    user_id = _current_user_id.get()
    if user_id is None:
        raise RuntimeError("No authenticated MCP user is active for this request")
    return user_id


@contextmanager
def mcp_user(user_id: str) -> Iterator[None]:
    """Run in-process MCP calls as a user the caller has already authenticated."""
    context_token = _current_user_id.set(user_id)
    try:
        yield
    finally:
        _current_user_id.reset(context_token)


def _user_for_token(token: str) -> str:
    claims = decode_token(token, audience="mcp")
    with SessionLocal() as db:
        user = db.get(User, claims.get("sub"))
        if not user or user.token_version != claims.get("ver"):
            raise HTTPException(status_code=401, detail="Token revoked")
        return user.id


class MCPBearerAuthMiddleware:
    """Validate Twiggy bearer tokens and scope the MCP call to one user."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        authorization = headers.get(b"authorization", b"").decode("latin-1")
        if not authorization.startswith("Bearer "):
            await JSONResponse(
                {"error": "unauthorized", "message": "Bearer token required"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )(scope, receive, send)
            return

        try:
            # In a thread, because waiting for the database here would hold up every other request.
            user_id = await to_thread.run_sync(_user_for_token, authorization[7:])
        except HTTPException:
            await JSONResponse(
                {"error": "unauthorized", "message": "Invalid or expired bearer token"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
            )(scope, receive, send)
            return

        with mcp_user(user_id):
            await self.app(scope, receive, send)
