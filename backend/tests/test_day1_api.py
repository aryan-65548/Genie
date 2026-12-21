from conftest import signup
from fastapi.testclient import TestClient

from app.auth import decode_token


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
