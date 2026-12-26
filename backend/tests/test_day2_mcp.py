import json

from conftest import eval_token
from fastapi.testclient import TestClient

from app.db import SessionLocal, engine
from app.mcp.server import mcp


def _mcp_tool_call(client: TestClient, token: str, request_id: int, name: str, arguments: dict) -> dict:
    response = client.post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "MCP-Protocol-Version": "2025-11-25",
        },
        follow_redirects=False,
        json={
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    assert response.status_code == 200, response.text
    data = next(line.removeprefix("data: ") for line in response.text.splitlines() if line.startswith("data: "))
    return json.loads(data)["result"]


def test_mcp_endpoint_requires_a_user_bearer_token(client: TestClient) -> None:
    response = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    invalid_token_response = client.post(
        "/mcp",
        headers={"Authorization": "Bearer invalid-token"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )

    assert response.status_code == 401
    metadata = "http://localhost:8000/.well-known/oauth-protected-resource/mcp"
    assert response.headers["www-authenticate"] == 'Bearer resource_metadata="{}"'.format(metadata)
    assert invalid_token_response.status_code == 401
    assert 'error="invalid_token"' in invalid_token_response.headers["www-authenticate"]


def test_mcp_endpoint_accepts_eval_token_and_is_mounted_at_mcp(client: TestClient) -> None:
    original_bind = SessionLocal.kw["bind"]
    SessionLocal.configure(bind=client.app.state.session_factory.kw["bind"])
    try:
        token_response = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        )
        assert token_response.status_code == 200, token_response.text
        token = token_response.json()["token"]

        response = client.post(
            "/mcp",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            },
            follow_redirects=False,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "twiggy-test", "version": "1.0"},
                },
            },
        )

        assert response.status_code == 200, response.text
        assert '"serverInfo":{"name":"Twiggy Genie"' in response.text

        tools_response = client.post(
            "/mcp",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
                "MCP-Protocol-Version": "2025-11-25",
            },
            follow_redirects=False,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        assert tools_response.status_code == 200, tools_response.text
        for tool_name in {tool.name for tool in mcp._tool_manager.list_tools()}:
            assert f'"name":"{tool_name}"' in tools_response.text

        search_result = _mcp_tool_call(client, token, 3, "search_restaurants", {"veg": True})
        assert "Test Kitchen" in str(search_result)
        assert "Closed Kitchen" in str(search_result)

        cart_result = _mcp_tool_call(client, token, 4, "add_to_cart", {"dish_id": "D0001", "qty": 1})
        assert "D0001" in str(cart_result)
        preview_result = _mcp_tool_call(client, token, 5, "preview_order", {})
        preview = preview_result["structuredContent"]
        assert preview["confirmation_id"]
        placed_result = _mcp_tool_call(
            client,
            token,
            6,
            "place_order",
            {"confirmation_id": preview["confirmation_id"]},
        )
        assert placed_result["structuredContent"]["status"] == "PLACED"
    finally:
        SessionLocal.configure(bind=original_bind or engine)


def test_mcp_registers_the_required_typed_tools() -> None:
    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    names = set(tools)

    assert names == {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
        "get_usual",  # Ours, beyond the eight in the brief.
    }
    max_price_schema = tools["search_restaurants"].parameters["properties"]["max_price"]["anyOf"][0]
    assert max_price_schema["type"] == "integer"
    assert max_price_schema["minimum"] == 0
    assert max_price_schema["maximum"] == 100000


def test_assistants_are_told_to_pass_on_what_the_user_says(client: TestClient) -> None:
    headers = {
        "Authorization": "Bearer " + eval_token(client),
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-06-18",
    }

    def ask(method: str, **params) -> str:
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        return client.post("/mcp", headers=headers, json=body).text

    hello = ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "t", "version": "1"})
    assert "wait for a clear yes" in hello
    tools = ask("tools/list")
    assert "Allergens the user mentions" in tools and "Limit for the whole order" in tools
