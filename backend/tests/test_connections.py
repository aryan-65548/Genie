"""Connecting an assistant with the sign-in page: the whole journey, and the ways someone might abuse it."""

import base64
import hashlib
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import signup
from fastapi.testclient import TestClient

from app.config import Settings
from app.models import OAuthClient, OAuthGrant
from app.rate_limit import register_limiter

CLAUDE = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")


def _auth(token: str) -> dict:
    return {"Authorization": "Bearer " + token}


def register(client: TestClient, redirect: str = CLAUDE, **extra: object):
    body = {"redirect_uris": [redirect], "client_name": "Claude", "token_endpoint_auth_method": "none", **extra}
    return client.post("/register", json=body)


def ask(client: TestClient, app: dict, **changes: str) -> str:
    """Open the authorize address as a browser would, and return where it leads."""
    query = {
        "response_type": "code",
        "client_id": app["client_id"],
        "redirect_uri": app["redirect_uris"][0],
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "state": "the-state",
        "scope": "twiggy offline_access",
        "resource": "http://localhost:8000/mcp",
        **changes,
    }
    response = client.get("/authorize", params=query, follow_redirects=False)
    return response.headers.get("location", "")


def allow(client: TestClient, web: dict, app: dict) -> str:
    signed = ask(client, app).split("#/connect/")[1]
    decision = client.post("/api/connections/decision", headers=web, json={"request": signed, "allow": True})
    back = urlsplit(decision.json()["redirect_to"])
    query = parse_qs(back.query)
    assert back._replace(query="").geturl() == app["redirect_uris"][0] and query["state"] == ["the-state"]
    return query["code"][0]


def redeem(client: TestClient, app: dict, code: str, **changes: str):
    form = {
        "grant_type": "authorization_code",
        "client_id": app["client_id"],
        "code": code,
        "redirect_uri": app["redirect_uris"][0],
        "code_verifier": VERIFIER,
        **changes,
    }
    return client.post("/token", data=form)


def renew(client: TestClient, app: dict, token: str):
    form = {"grant_type": "refresh_token", "client_id": app["client_id"], "refresh_token": token}
    return client.post("/token", data=form)


def mcp_status(client: TestClient, token: str) -> int:
    return client.post("/mcp", headers=_auth(token), json={}).status_code


def test_an_assistant_finds_the_sign_in_page_by_itself(client: TestClient) -> None:
    challenge = client.post("/mcp", json={}).headers["www-authenticate"]
    resource = client.get(urlsplit(challenge.split('"')[1]).path).json()
    assert resource["resource"] == "http://localhost:8000/mcp"
    server = client.get("/.well-known/oauth-authorization-server").json()
    assert server["issuer"] == resource["authorization_servers"][0]
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert "offline_access" in server["scopes_supported"]
    assert {"authorization_endpoint", "token_endpoint", "registration_endpoint"} <= server.keys()


def test_connecting_ordering_renewing_and_disconnecting(client: TestClient, mcp_call) -> None:
    web = _auth(signup(client, diet="jain"))
    app = register(client).json()
    signed = ask(client, app).split("#/connect/")[1]
    details = client.post("/api/connections/request", headers=web, json={"request": signed}).json()
    assert details == {"app": "Claude", "returns_to": "claude.ai"}
    code = allow(client, web, app)
    assert client.get("/api/connections", headers=web).json() == []  # Not connected until the app collects it.

    tokens = redeem(client, app, code).json()
    mcp_call(tokens["access_token"], "add_to_cart", dish_id="D0001", qty=1)
    assert client.get("/api/cart", headers=web).json()["items"][0]["dish_id"] == "D0001"
    assert client.get("/api/profile", headers=_auth(tokens["access_token"])).status_code == 401  # MCP only.

    renewed = renew(client, app, tokens["refresh_token"]).json()
    assert mcp_status(client, renewed["access_token"]) != 401
    assert renew(client, app, tokens["refresh_token"]).json()["error"] == "invalid_grant"  # Each works once.

    [connection] = client.get("/api/connections", headers=web).json()
    assert connection["app"] == "Claude"
    stranger = _auth(signup(client, email="other@example.com"))
    client.delete("/api/connections/" + connection["id"], headers=stranger)
    assert mcp_status(client, renewed["access_token"]) != 401
    client.delete("/api/connections/" + connection["id"], headers=web)
    assert mcp_status(client, renewed["access_token"]) == 401
    assert renew(client, app, renewed["refresh_token"]).json()["error"] == "invalid_grant"


def test_signing_out_of_the_website_keeps_the_assistant_connected(client: TestClient) -> None:
    web = _auth(signup(client))
    app = register(client).json()
    tokens = redeem(client, app, allow(client, web, app)).json()
    client.post("/auth/logout", headers=web)
    assert mcp_status(client, tokens["access_token"]) != 401
    assert client.post("/revoke", data={"client_id": app["client_id"], "token": tokens["refresh_token"]}).is_success
    assert mcp_status(client, tokens["access_token"]) == 401


def test_a_code_needs_the_right_app_and_secret_and_works_once(client: TestClient) -> None:
    web = _auth(signup(client))
    app, other = register(client).json(), register(client).json()
    code = allow(client, web, app)
    assert redeem(client, app, code, code_verifier="w" * 64).json()["error"] == "invalid_grant"
    assert redeem(client, other, code).json()["error"] == "invalid_grant"
    assert redeem(client, app, code).status_code == 200
    assert redeem(client, app, code).json()["error"] == "invalid_grant"

    late = allow(client, web, app)
    with client.app.state.session_factory.begin() as db:
        db.query(OAuthGrant).filter(OAuthGrant.connected.is_(False)).update(
            {"expires_at": datetime.utcnow() - timedelta(seconds=1)}
        )
    assert redeem(client, app, late).json()["error"] == "invalid_grant"


def test_an_app_with_a_secret_must_send_it(client: TestClient) -> None:
    web = _auth(signup(client))
    app = register(client, token_endpoint_auth_method="client_secret_post").json()
    code = allow(client, web, app)
    assert redeem(client, app, code).status_code == 401
    assert redeem(client, app, code, client_secret="wrong").status_code == 401
    assert redeem(client, app, code, client_secret=app["client_secret"]).status_code == 200
    with client.app.state.session_factory() as db:
        assert app["client_secret"] not in db.get(OAuthClient, app["client_id"]).info_json


def test_saying_no_gives_nothing(client: TestClient) -> None:
    web = _auth(signup(client))
    signed = ask(client, register(client).json()).split("#/connect/")[1]
    assert client.post("/api/connections/decision", json={"request": signed, "allow": True}).status_code == 401
    answer = client.post("/api/connections/decision", headers=web, json={"request": signed, "allow": False}).json()
    assert parse_qs(urlsplit(answer["redirect_to"]).query) == {"error": ["access_denied"], "state": ["the-state"]}
    for bad in (signed[:-2] + "xx", web["Authorization"][7:], "nonsense"):
        reply = client.post("/api/connections/decision", headers=web, json={"request": bad, "allow": True})
        assert reply.status_code == 400


@pytest.mark.parametrize(
    "redirect",
    ["javascript:alert(1)", "data:text/html,x", "http://evil.example/cb", "https://a@evil.example/", "file:///etc/x"],
)
def test_unsafe_return_addresses_cannot_register(client: TestClient, redirect: str) -> None:
    assert register(client, redirect).status_code == 400


def test_the_browser_is_never_sent_to_an_unregistered_address(client: TestClient) -> None:
    app = register(client).json()
    assert "evil" not in ask(client, app, redirect_uri="https://evil.example/cb")
    assert "error=invalid_target" in ask(client, app, resource="https://elsewhere.example/mcp")
    assert "#/connect/" not in ask(client, app, code_challenge="")


def test_registrations_are_limited(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(register_limiter, "limit", 2)
    assert [register(client).status_code for _ in range(3)] == [201, 201, 429]


@pytest.mark.parametrize(
    ("settings", "url"),
    [
        ({}, "http://localhost:8000"),
        ({"render_external_hostname": "genie.onrender.com"}, "https://genie.onrender.com"),
        ({"render_external_hostname": "x.onrender.com", "public_hostname": "genie.example"}, "https://genie.example"),
    ],
)
def test_public_address(settings: dict, url: str) -> None:
    values = {"public_hostname": "localhost:8000", "render_external_hostname": "", **settings}
    assert Settings(_env_file=None, **values).public_url == url
