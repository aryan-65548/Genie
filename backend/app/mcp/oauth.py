"""Lets an assistant such as Claude connect with a sign-in page instead of a pasted key (OAuth 2.1 with PKCE).

The MCP library runs the protocol's endpoints. This module decides who may connect and remembers each connection.
Only hashes of codes and refresh tokens are stored, and deleting a connection cuts the assistant off at once.
"""

import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from anyio import to_thread
from fastapi import HTTPException, Request
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.server.auth.routes import create_auth_routes, create_protected_resource_routes
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyHttpUrl
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from app.auth import create_token, decode_token, new_user_id, sign_token
from app.config import get_settings
from app.db import SessionLocal
from app.models import OAuthClient, OAuthGrant, User
from app.rate_limit import client_ip, register_limiter

SCOPES = ["twiggy", "offline_access"]
REQUEST_SECONDS = 30 * 60  # Long enough to create an account on the way.
CODE_SECONDS = 5 * 60
ACCESS_SECONDS = 60 * 60
REFRESH_DAYS = 30
CLIENT_DAYS = 30
MAX_CLIENT_BYTES = 8 * 1024
# Desktop apps that open their own links. Anything else, such as javascript:, is refused.
APP_SCHEMES = {"cursor", "vscode", "vscode-insiders"}
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def mcp_url() -> str:
    return get_settings().public_url + "/mcp"


def resource_metadata_url() -> str:
    return get_settings().public_url + "/.well-known/oauth-protected-resource/mcp"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _client_secret(client_id: str) -> str:
    """Worked out from the id, so no client secret is ever stored."""
    key = get_settings().jwt_secret.encode()
    return hmac.new(key, b"oauth-client:" + client_id.encode(), hashlib.sha256).hexdigest()


def _safe_redirect(uri: str) -> bool:
    parts = urlsplit(uri)
    if parts.username or parts.password:
        return False
    return (
        (parts.scheme == "https" and bool(parts.hostname))
        or (parts.scheme == "http" and parts.hostname in LOOPBACK)
        or parts.scheme in APP_SCHEMES
    )


def _tokens(grant: OAuthGrant, user: User, refresh_token: str) -> OAuthToken:
    return OAuthToken(
        access_token=create_token(user, "mcp", ttl=ACCESS_SECONDS, gid=grant.id),
        expires_in=ACCESS_SECONDS,
        refresh_token=refresh_token,
        scope=" ".join(SCOPES),
    )


def _save_client(client: OAuthClientInformationFull) -> None:
    now = datetime.utcnow()
    with SessionLocal.begin() as db:
        # Forget apps that registered long ago and are not connected to anyone.
        connected = select(OAuthGrant.client_id)
        old = now - timedelta(days=CLIENT_DAYS)
        db.execute(delete(OAuthClient).where(OAuthClient.created_at < old, OAuthClient.id.not_in(connected)))
        info = client.model_dump_json(exclude={"client_secret"}, exclude_none=True)
        db.add(OAuthClient(id=client.client_id, info_json=info, created_at=now))


def _load_client(client_id: str) -> OAuthClientInformationFull | None:
    with SessionLocal() as db:
        row = db.get(OAuthClient, client_id)
    if not row:
        return None
    client = OAuthClientInformationFull.model_validate_json(row.info_json)
    if client.token_endpoint_auth_method != "none":
        client.client_secret = _client_secret(client_id)
    return client


def _load_code(client_id: str, code: str) -> AuthorizationCode | None:
    with SessionLocal() as db:
        grant = db.scalar(
            select(OAuthGrant).where(OAuthGrant.secret_hash == _hash("code:" + code), OAuthGrant.client_id == client_id)
        )
    if not grant:
        return None
    return AuthorizationCode(
        code=code,
        scopes=SCOPES,
        expires_at=grant.expires_at.replace(tzinfo=UTC).timestamp(),
        client_id=client_id,
        subject=grant.user_id,
        **json.loads(grant.request_json),
    )


def _load_refresh(client_id: str, token: str) -> RefreshToken | None:
    with SessionLocal() as db:
        grant = db.scalar(
            select(OAuthGrant).where(
                OAuthGrant.secret_hash == _hash("refresh:" + token), OAuthGrant.client_id == client_id
            )
        )
    if not grant:
        return None
    expires = int(grant.expires_at.replace(tzinfo=UTC).timestamp())
    return RefreshToken(token=token, client_id=client_id, scopes=SCOPES, expires_at=expires, subject=grant.user_id)


def _exchange(client_id: str, used: str) -> OAuthToken:
    """Swap a code or refresh token for new tokens. The conditional write lets each one work only once."""
    refresh_token = secrets.token_urlsafe(32)
    now = datetime.utcnow()
    with SessionLocal.begin() as db:
        grant = db.scalar(
            select(OAuthGrant).where(OAuthGrant.secret_hash == _hash(used), OAuthGrant.client_id == client_id)
        )
        claimed = grant and db.execute(
            update(OAuthGrant)
            .where(OAuthGrant.id == grant.id, OAuthGrant.secret_hash == _hash(used), OAuthGrant.expires_at > now)
            .values(
                secret_hash=_hash("refresh:" + refresh_token),
                expires_at=now + timedelta(days=REFRESH_DAYS),
                connected=True,
            )
            .execution_options(synchronize_session=False)
        )
        if not claimed or claimed.rowcount != 1:
            raise TokenError("invalid_grant", "This has expired or was already used")
        return _tokens(grant, db.get(User, grant.user_id), refresh_token)


def _load_access(token: str) -> AccessToken | None:
    try:
        claims = decode_token(token, audience="mcp")
    except HTTPException:
        return None
    with SessionLocal() as db:
        grant = db.get(OAuthGrant, claims.get("gid") or "")
    if not grant:
        return None
    return AccessToken(token=token, client_id=grant.client_id, scopes=SCOPES, subject=grant.user_id)


def _revoke(token: AccessToken | RefreshToken) -> None:
    with SessionLocal.begin() as db:
        if isinstance(token, RefreshToken):
            db.execute(delete(OAuthGrant).where(OAuthGrant.secret_hash == _hash("refresh:" + token.token)))
        else:
            gid = decode_token(token.token, audience="mcp")["gid"]
            db.execute(delete(OAuthGrant).where(OAuthGrant.id == gid))


class Provider(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):
    """What the MCP library asks us. Database work runs in threads, so it never holds up other requests."""

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return await to_thread.run_sync(_load_client, client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(uri) for uri in client_info.redirect_uris or []]
        if not uris or not all(map(_safe_redirect, uris)):
            raise RegistrationError("invalid_redirect_uri", "Use https, a loopback address, or a supported app link")
        if len(client_info.model_dump_json()) > MAX_CLIENT_BYTES:
            raise RegistrationError("invalid_client_metadata", "Too much client information")
        client_info.scope = " ".join(SCOPES)
        if client_info.client_secret:
            client_info.client_secret = _client_secret(client_info.client_id)
        await to_thread.run_sync(_save_client, client_info)

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        """Send the browser to our own page, where the user signs in and decides."""
        if params.resource and params.resource.rstrip("/") != mcp_url():
            raise AuthorizeError("invalid_target", "This server only gives access to " + mcp_url())
        if len(params.code_challenge) != 43:  # Every SHA-256 challenge is this long.
            raise AuthorizeError("invalid_request", "A valid S256 code_challenge is required")
        request = {
            "client_id": client.client_id,
            "state": params.state,
            "code_challenge": params.code_challenge,
            "redirect_uri": str(params.redirect_uri),
            "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
            "resource": params.resource,
        }
        settings = get_settings()
        web = settings.frontend_origin.rstrip("/") or settings.public_url
        # After the #, so the request never reaches a server log.
        return "{}/#/connect/{}".format(web, sign_token(request, "oauth-request", REQUEST_SECONDS))

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        return await to_thread.run_sync(_load_code, client.client_id, authorization_code)

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        return await to_thread.run_sync(_exchange, client.client_id, "code:" + authorization_code.code)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        return await to_thread.run_sync(_load_refresh, client.client_id, refresh_token)

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        return await to_thread.run_sync(_exchange, client.client_id, "refresh:" + refresh_token.token)

    async def load_access_token(self, token: str) -> AccessToken | None:
        return await to_thread.run_sync(_load_access, token)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        await to_thread.run_sync(_revoke, token)


def _open_request(db: Session, signed: str) -> tuple[dict, OAuthClientInformationFull]:
    try:
        request = decode_token(signed, audience="oauth-request")
    except HTTPException as exc:
        raise HTTPException(400, detail="This link has expired. Go back to the app and connect again.") from exc
    client = db.get(OAuthClient, request["client_id"])
    if not client:
        raise HTTPException(400, detail="We don't recognise this app. Go back to it and connect again.")
    return request, OAuthClientInformationFull.model_validate_json(client.info_json)


def _app_name(client: OAuthClientInformationFull) -> str:
    return " ".join((client.client_name or "").split())[:60] or "An app"


def describe_request(db: Session, signed: str) -> dict:
    """What the user needs to know before deciding. The app chose its own name, so where it leads is shown too."""
    request, client = _open_request(db, signed)
    target = urlsplit(request["redirect_uri"])
    if target.hostname in LOOPBACK:
        place = "an app on this computer"
    else:
        place = target.hostname if target.scheme == "https" else "the {} app".format(target.scheme)
    return {"app": _app_name(client), "returns_to": place}


def decide_request(db: Session, user: User, signed: str, allow: bool) -> str:
    """Record the user's choice and return the address that takes them back to the app."""
    request, client = _open_request(db, signed)
    back, state = request["redirect_uri"], request["state"]
    if not allow:
        return construct_redirect_uri(back, error="access_denied", state=state)
    now = datetime.utcnow()
    code = secrets.token_urlsafe(32)
    # Codes nobody used, and connections that ran out.
    db.execute(delete(OAuthGrant).where(OAuthGrant.expires_at < now))
    kept = ("code_challenge", "redirect_uri", "redirect_uri_provided_explicitly", "resource")
    db.add(
        OAuthGrant(
            id=new_user_id(),
            user_id=user.id,
            client_id=request["client_id"],
            app_name=_app_name(client),
            secret_hash=_hash("code:" + code),
            request_json=json.dumps({key: request[key] for key in kept}),
            connected=False,
            created_at=now,
            expires_at=now + timedelta(seconds=CODE_SECONDS),
        )
    )
    db.commit()
    return construct_redirect_uri(back, code=code, state=state)


def list_connections(db: Session, user: User) -> list[dict]:
    grants = db.scalars(
        select(OAuthGrant)
        .where(OAuthGrant.user_id == user.id, OAuthGrant.connected, OAuthGrant.expires_at > datetime.utcnow())
        .order_by(OAuthGrant.created_at.desc())
    )
    return [{"id": g.id, "app": g.app_name, "connected_at": g.created_at.isoformat() + "Z"} for g in grants]


def disconnect(db: Session, user: User, grant_id: str) -> None:
    db.execute(delete(OAuthGrant).where(OAuthGrant.id == grant_id, OAuthGrant.user_id == user.id))
    db.commit()


def _limited(app: ASGIApp) -> ASGIApp:
    async def limited(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["method"] == "POST":
            try:
                register_limiter.hit(client_ip(Request(scope)))
            except HTTPException as exc:
                body = {"error": "temporarily_unavailable", "error_description": exc.detail}
                await JSONResponse(body, status_code=exc.status_code, headers=exc.headers)(scope, receive, send)
                return
        await app(scope, receive, send)

    return limited


def oauth_routes() -> list[Route]:
    issuer = AnyHttpUrl(get_settings().public_url)
    routes = create_auth_routes(
        Provider(),
        issuer,
        client_registration_options=ClientRegistrationOptions(enabled=True, valid_scopes=SCOPES, default_scopes=SCOPES),
        revocation_options=RevocationOptions(enabled=True),
    )
    for route in routes:
        if route.path == "/register":
            route.app = _limited(route.app)
    return routes + create_protected_resource_routes(
        AnyHttpUrl(mcp_url()), [issuer], scopes_supported=SCOPES, resource_name="Twiggy Genie"
    )
