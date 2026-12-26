"""What every HTTP response needs in production: a request id, a log line, limits, and browser protections."""

import json
import logging
import secrets
import sys
import time
from datetime import UTC, datetime

from fastapi import HTTPException
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 256 * 1024
_RAZORPAY = "https://*.razorpay.com"
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self' " + _RAZORPAY,
        "frame-src " + _RAZORPAY,
        "connect-src 'self' " + _RAZORPAY,
        "img-src 'self' data: " + _RAZORPAY,
        # Razorpay's payment window styles itself inline.
        "style-src 'self' 'unsafe-inline'",
        "form-action 'self' " + _RAZORPAY,
        "object-src 'none'",
        "base-uri 'none'",
        "frame-ancestors 'none'",
    ]
)
# The API docs load their page from a CDN, so the policy above would leave them blank.
_DOCS = ("/docs", "/redoc")


class JsonFormatter(logging.Formatter):
    """One JSON object per line, which log services can search."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def configure_logging() -> None:
    app_logger = logging.getLogger("app")
    if not app_logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(JsonFormatter())
        app_logger.addHandler(handler)
        app_logger.setLevel(logging.INFO)
        # The MCP library adds its own handler to the root logger, which would print every line again.
        app_logger.propagate = False
    # Our own request log replaces this one, which also records query strings.
    logging.getLogger("uvicorn.access").disabled = True


class RequestMiddleware:
    """Outermost layer. Logs never include bodies, query strings, tokens, or addresses."""

    def __init__(self, app: ASGIApp, https: bool) -> None:
        self.app = app
        self.https = https

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        request_id = secrets.token_hex(8)
        started = time.perf_counter()
        status = 0
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_BODY_BYTES:
                raise HTTPException(413, detail="Request is too large")
            return message

        async def protected_send(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
                if not path.startswith(_DOCS):
                    headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
                if self.https:
                    headers["Strict-Transport-Security"] = "max-age=31536000"
                # Answers about a person must not be kept by a shared cache.
                if path.startswith(("/api", "/auth")):
                    headers.setdefault("Cache-Control", "no-store")
            await send(message)

        async def refuse(code: int, detail: str) -> None:
            await JSONResponse({"detail": detail}, status_code=code)(scope, receive, protected_send)

        try:
            size = Headers(scope=scope).get("content-length", "0")
            if size.isdigit() and int(size) > MAX_BODY_BYTES:
                await refuse(413, "Request is too large")
            else:
                await self.app(scope, limited_receive, protected_send)
        except Exception:
            logger.exception("Request failed", extra={"fields": {"request_id": request_id, "path": path}})
            if status:  # The answer has already begun, so all we can do is break it off.
                raise
            await refuse(500, "Something went wrong on our side. Please try again.")
        finally:
            if path != "/health":
                fields = {
                    "request_id": request_id,
                    "method": scope["method"],
                    "path": path,
                    "status": status,
                    "ms": round((time.perf_counter() - started) * 1000, 1),
                }
                logger.info("request", extra={"fields": fields})


class WebApp(StaticFiles):
    """The built web app. Asset names change with their contents, so browsers may keep them for good."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        known = path.startswith("assets/") and response.status_code in (200, 304)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if known else "no-cache"
        return response
