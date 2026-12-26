from datetime import datetime, timedelta

from conftest import signup
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth import decode_token
from app.models import Confirmation
from app.rate_limit import eval_token_limiter


def test_signup_login_refresh_and_eval_token(client: TestClient) -> None:
    access_token = signup(client)
    assert decode_token(access_token, audience="web")["aud"] == "web"
    assert "twiggy_refresh" in client.cookies

    response = client.post("/auth/refresh")
    assert response.status_code == 200
    assert decode_token(response.json()["token"], audience="web")["aud"] == "web"
    assert client.cookies["twiggy_refresh"]

    login = client.post("/auth/login", json={"email": "test@example.com", "password": "correct-horse-battery-staple"})
    assert login.status_code == 200

    logout = client.post("/auth/logout", headers={"Authorization": "Bearer " + login.json()["token"]})
    assert logout.status_code == 204
    assert client.post("/auth/refresh").status_code == 401

    eval_response = client.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Bengaluru",
            "budget": 500,
        },
    )
    assert eval_response.status_code == 200
    assert set(eval_response.json()) == {"token"}
    assert decode_token(eval_response.json()["token"], audience="mcp")["aud"] == "mcp"
    mcp_headers = {"Authorization": "Bearer " + eval_response.json()["token"]}
    assert client.get("/api/profile", headers=mcp_headers).status_code == 401


def test_allergen_and_diet_guardrails_apply_when_adding(client: TestClient) -> None:
    token = signup(client, diet="veg", allergens=["peanut"])
    headers = {"Authorization": "Bearer " + token}

    peanut = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0003", "qty": 1})
    assert peanut.status_code == 409
    assert peanut.json()["detail"]["code"] == "ALLERGEN_BLOCKED"

    meat = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0002", "qty": 1})
    assert meat.status_code == 409
    assert meat.json()["detail"]["code"] == "DIET_BLOCKED"


def test_closed_restaurant_cannot_accept_cart_items(client: TestClient) -> None:
    token = signup(client)
    response = client.post(
        "/api/cart/items", headers={"Authorization": "Bearer " + token}, json={"dish_id": "D0004", "qty": 1}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "RESTAURANT_CLOSED"


def test_menu_marks_profile_incompatible_dishes(client: TestClient) -> None:
    token = signup(client, diet="jain", allergens=["peanut"])
    response = client.get("/api/restaurants/R001/menu", headers={"Authorization": "Bearer " + token})
    assert response.status_code == 200
    dishes = {dish["id"]: dish for dish in response.json()["dishes"]}
    assert dishes["D0001"]["allowed"] is True
    assert dishes["D0002"]["blocked_reason"] == "DIET_BLOCKED"
    assert dishes["D0003"]["blocked_reason"] == "ALLERGEN_BLOCKED"
    assert "description" not in response.json()["restaurant"]


def test_restaurant_filters_include_veg_price_rating_and_eta(client: TestClient) -> None:
    token = signup(client)
    headers = {"Authorization": "Bearer " + token}
    response = client.get(
        "/api/restaurants",
        params={"cuisine": "South Indian", "veg": "true", "max_price": 300, "min_rating": 4.5, "max_eta": 10},
        headers=headers,
    )
    assert response.status_code == 200
    assert [restaurant["id"] for restaurant in response.json()] == ["R001"]
    matching = response.json()[0]["matching_dishes"]
    assert all(dish["veg_type"] == "veg" and dish["price"] <= 300 for dish in matching)
    assert response.json()[0]["eta_minutes"] <= 10

    too_fast = client.get("/api/restaurants", params={"max_eta": 9}, headers=headers)
    assert too_fast.status_code == 200
    assert too_fast.json() == []


def test_confirmation_places_once_and_order_is_user_scoped(client: TestClient) -> None:
    token = signup(client)
    headers = {"Authorization": "Bearer " + token}
    added = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "qty": 1})
    assert added.status_code == 200
    preview = client.post("/api/orders/preview", headers=headers, json={})
    assert preview.status_code == 200
    confirmation_id = preview.json()["confirmation_id"]

    placed = client.post("/api/orders", headers=headers, json={"confirmation_id": confirmation_id})
    assert placed.status_code == 200
    order_id = placed.json()["id"]
    assert placed.json()["status"] == "PLACED"

    reused = client.post("/api/orders", headers=headers, json={"confirmation_id": confirmation_id})
    assert reused.status_code == 409
    other_user = signup(client, diet="jain", email="other@example.com")
    hidden = client.get("/api/orders/" + order_id, headers={"Authorization": "Bearer " + other_user})
    assert hidden.status_code == 404


def test_large_order_requires_signed_ack_and_profile_change_invalidates_preview(client: TestClient) -> None:
    token = signup(client)
    headers = {"Authorization": "Bearer " + token}
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "qty": 6})

    challenge = client.post("/api/orders/preview", headers=headers, json={}).json()
    assert challenge["requires_large_order_ack"] is True
    assert "confirmation_id" not in challenge
    preview = client.post(
        "/api/orders/preview", headers=headers, json={"large_order_ack": challenge["large_order_ack"]}
    ).json()
    assert "confirmation_id" in preview

    updated = client.put("/api/profile", headers=headers, json={"allergens": ["peanut"]})
    assert updated.status_code == 200
    placed = client.post("/api/orders", headers=headers, json={"confirmation_id": preview["confirmation_id"]})
    assert placed.status_code == 409
    assert placed.json()["detail"]["code"] == "CONFIRMATION_INVALID"


def test_expired_preview_is_rejected_and_order_can_be_cancelled(client: TestClient) -> None:
    token = signup(client)
    headers = {"Authorization": "Bearer " + token}
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "qty": 1})
    preview = client.post("/api/orders/preview", headers=headers, json={}).json()

    with client.app.state.session_factory.begin() as db:
        confirmation = db.scalar(select(Confirmation))
        confirmation.expires_at = datetime.utcnow() - timedelta(seconds=1)

    expired = client.post("/api/orders", headers=headers, json={"confirmation_id": preview["confirmation_id"]})
    assert expired.status_code == 409
    assert expired.json()["detail"]["code"] == "CONFIRMATION_INVALID"

    refreshed_preview = client.post("/api/orders/preview", headers=headers, json={}).json()
    placed = client.post("/api/orders", headers=headers, json={"confirmation_id": refreshed_preview["confirmation_id"]})
    assert placed.status_code == 200
    cancelled = client.post("/api/orders/{}/cancel".format(placed.json()["id"]), headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"


def test_eval_token_endpoint_limits_requests_by_ip(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(eval_token_limiter, "limit", 1)
    payload = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    assert client.post("/api/eval/token", json=payload).status_code == 200
    limited = client.post("/api/eval/token", json=payload)
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "60"


def test_browsing_shows_the_lowest_price_and_the_same_eta_as_the_menu(client: TestClient) -> None:
    headers = {"Authorization": "Bearer " + signup(client)}
    card = next(row for row in client.get("/api/restaurants", headers=headers).json() if row["id"] == "R001")
    assert card["price_from"] == 200
    menu = client.get("/api/restaurants/R001/menu", headers=headers).json()
    assert menu["restaurant"]["eta_minutes"] == card["eta_minutes"]


def test_a_name_is_optional_tidied_and_can_be_changed(client: TestClient) -> None:
    details = {"password": "long-enough-1", "diet": "veg", "address_line": "x", "city": "Pune"}
    named = client.post("/auth/signup", json={**details, "email": "a@example.com", "name": "  Asha \n Rao "})
    assert named.json()["profile"]["name"] == "Asha Rao"
    unnamed = client.post("/auth/signup", json={**details, "email": "b@example.com"})
    assert unnamed.status_code == 201 and unnamed.json()["profile"]["name"] == ""
    too_long = client.post("/auth/signup", json={**details, "email": "c@example.com", "name": "x" * 61})
    assert too_long.status_code == 422

    headers = {"Authorization": "Bearer " + named.json()["token"]}
    assert client.put("/api/profile", headers=headers, json={"budget": 300}).json()["name"] == "Asha Rao"
    assert client.put("/api/profile", headers=headers, json={"name": "Asha"}).json()["name"] == "Asha"
    assert client.put("/api/profile", headers=headers, json={"name": ""}).json()["name"] == ""
    assert client.get("/api/profile", headers=headers).json()["name"] == ""
