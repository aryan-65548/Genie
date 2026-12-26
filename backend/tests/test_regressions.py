import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import eval_token, signup
from fastapi.testclient import TestClient

from app import api
from app.allergens import normalize_allergens
from app.config import Settings, get_settings, require_private_jwt_secret
from app.db import _database_url
from app.main import create_app
from app.mcp.server import mcp
from app.models import Dish, Order, Profile, Restaurant
from app.rate_limit import login_limiter

BACKEND = Path(__file__).resolve().parent.parent


def _error(result: dict) -> dict:
    assert result["isError"] is True
    text = result["content"][0]["text"]
    return json.loads(text[text.index("{") :])


def _auth(token: str) -> dict:
    return {"Authorization": "Bearer " + token}


def _add_venue(client: TestClient, restaurant_id: str, name: str, cuisine: str, dishes: list[tuple], **extra) -> None:
    with client.app.state.session_factory.begin() as db:
        values = {"city": "Bengaluru", "rating": 4.0, "lat": 13.04, "lng": 77.61, **extra}
        db.add(Restaurant(id=restaurant_id, name=name, cuisine=cuisine, **values))
        for number, (dish_name, prep_minutes) in enumerate(dishes):
            db.add(
                Dish(
                    id="{}-{}".format(restaurant_id, number),
                    restaurant_id=restaurant_id,
                    name=dish_name,
                    price=100,
                    prep_minutes=prep_minutes,
                )
            )


def _search(client: TestClient, token: str, **params) -> dict[str, list[str]]:
    response = client.get("/api/restaurants", params=params, headers=_auth(token))
    assert response.status_code == 200, response.text
    return {row["id"]: [dish["name"] for dish in row["matching_dishes"]] for row in response.json()}


def test_migrations_build_the_current_schema_from_an_empty_database(tmp_path: Path) -> None:
    env = {**os.environ, "DATABASE_URL": "sqlite:///{}".format(tmp_path / "fresh.db")}
    for command in (["upgrade", "head"], ["check"], ["downgrade", "base"], ["upgrade", "head"]):
        done = subprocess.run(
            [sys.executable, "-m", "alembic", *command], cwd=BACKEND, env=env, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stdout + done.stderr


def test_search_matches_dish_names(client: TestClient) -> None:
    _add_venue(client, "R010", "Biryani Hub 1", "Biryani", [("Chicken Kathi Roll", 10), ("Chicken Biryani", 10)])
    token = signup(client, diet="nonveg")
    assert _search(client, token, q="chicken curry") == {"R001": ["Chicken Curry"]}
    assert _search(client, token, q="Dosas")["R001"] == ["Plain Dosa"]
    # A roll from a venue called "Biryani Hub" is not a chicken biryani.
    assert _search(client, token, q="chicken biryani") == {"R010": ["Chicken Biryani"]}
    assert set(_search(client, token, q="biryani hub")["R010"]) == {"Chicken Kathi Roll", "Chicken Biryani"}
    assert _search(client, token, q="south indian dosa") == {"R001": ["Plain Dosa"]}
    assert _search(client, token, q="sushi") == {}


def test_search_matches_whole_numbers_in_restaurant_names(client: TestClient) -> None:
    _add_venue(client, "R010", "Spice House 7", "Chinese", [("Noodles", 10)])
    _add_venue(client, "R011", "Spice House 71", "Chinese", [("Noodles", 10)])
    assert set(_search(client, signup(client), q="Spice House 7")) == {"R010"}


def test_max_eta_applies_to_every_matching_dish(client: TestClient) -> None:
    _add_venue(client, "R010", "Slow Kitchen", "Thali", [("Quick Thali", 10), ("Slow Thali", 60)])
    assert _search(client, signup(client), q="thali", max_eta=30) == {"R010": ["Quick Thali"]}


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (["Peanuts"], ["peanut"]),
        (["tree nuts"], ["tree_nut"]),
        (["Tree-Nut", " "], ["tree_nut"]),
        (["nuts"], ["peanut", "tree_nut"]),
        (["milk", "dairy", "eggs", "prawns"], ["dairy", "egg", "shellfish"]),
        (["peanut allergy", "soy sauce"], ["peanut", "soy"]),
        (["seafood"], ["fish", "shellfish"]),
        (["fish and peanuts, Sesame Seeds"], ["fish", "peanut", "sesame seeds"]),
        (["None", "n/a", "!!"], []),
    ],
)
def test_allergen_names_become_dataset_tags(given: list[str], expected: list[str]) -> None:
    assert normalize_allergens(given) == expected


@pytest.mark.parametrize("name", ["peanuts", "nuts", "groundnut"])
def test_allergen_synonyms_block_the_dish(client: TestClient, mcp_call, name: str) -> None:
    token = eval_token(client, allergens=[name])
    assert _error(mcp_call(token, "add_to_cart", dish_id="D0003", qty=1))["code"] == "ALLERGEN_BLOCKED"
    other = eval_token(client)
    blocked = mcp_call(other, "add_to_cart", dish_id="D0003", qty=1, exclude_allergens=[name])
    assert _error(blocked)["code"] == "ALLERGEN_BLOCKED"


def test_profiles_saved_before_validation_are_still_protected(client: TestClient) -> None:
    token = signup(client)
    with client.app.state.session_factory.begin() as db:
        db.query(Profile).update({"allergens_json": '["peanuts"]'})
    response = client.post("/api/cart/items", headers=_auth(token), json={"dish_id": "D0003", "qty": 1})
    assert response.json()["detail"]["code"] == "ALLERGEN_BLOCKED"


def test_untracked_allergens_are_accepted_matched_by_name_and_flagged(client: TestClient, mcp_call) -> None:
    _add_venue(client, "R010", "Coast", "Coastal", [("Fish Fry", 10), ("Plain Rice", 10)])
    token = eval_token(client, allergens=["Fish"])
    assert _error(mcp_call(token, "add_to_cart", dish_id="R010-0", qty=1))["code"] == "ALLERGEN_BLOCKED"
    search = mcp_call(token, "search_restaurants", query="coast")["structuredContent"]
    assert [dish["name"] for dish in search["restaurants"][0]["matching_dishes"]] == ["Plain Rice"]
    menu = mcp_call(token, "get_menu", restaurant_id="R010")["structuredContent"]
    cart = mcp_call(token, "add_to_cart", dish_id="R010-1", qty=1)["structuredContent"]
    preview = mcp_call(token, "preview_order")["structuredContent"]
    for result in (search, menu, cart, preview):
        assert len(result["warnings"]) == 1 and "fish" in result["warnings"][0]

    # The same protection applies when the allergen is given for one cart only.
    other = eval_token(client)
    cart = mcp_call(other, "add_to_cart", dish_id="R010-1", qty=1, exclude_allergens=["fish"])["structuredContent"]
    assert "fish" in cart["warnings"][0]
    assert _error(mcp_call(other, "add_to_cart", dish_id="R010-0", qty=1))["code"] == "ALLERGEN_BLOCKED"


def test_punctuation_or_none_as_an_allergen_blocks_nothing(client: TestClient, mcp_call) -> None:
    token = eval_token(client, allergens=["none", "!!", ""])
    cart = mcp_call(token, "add_to_cart", dish_id="D0001", qty=1)["structuredContent"]
    assert (cart["total"], cart["warnings"]) == (343, [])


def test_ordering_tools_tell_clients_to_ask_the_user() -> None:
    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    assert tools["place_order"].annotations.destructive_hint is True
    assert "explicitly said yes" in tools["place_order"].description
    assert tools["search_restaurants"].annotations.read_only_hint is True


def test_health_answers_uptime_monitors(client: TestClient) -> None:
    assert client.head("/health").status_code == 200
    assert client.get("/health").json() == {"status": "ok"}


def test_hosted_postgres_urls_use_the_installed_driver() -> None:
    for scheme in ("postgres", "postgresql"):
        assert _database_url(scheme + "://u:p@host/db?sslmode=require") == (
            "postgresql+psycopg://u:p@host/db?sslmode=require"
        )


def test_seed_needs_migrations_and_can_be_repeated(tmp_path: Path) -> None:
    env = {**os.environ, "DATABASE_URL": "sqlite:///{}".format(tmp_path / "seed.db")}

    def run(*command: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", *command], cwd=BACKEND, env=env, capture_output=True, text=True)

    early = run("scripts.seed")
    assert early.returncode != 0
    assert early.stderr.strip().startswith("The database has no tables yet.")
    assert run("alembic", "upgrade", "head").returncode == 0
    for _ in range(2):
        seeded = run("scripts.seed")
        assert seeded.returncode == 0, seeded.stderr
        assert "Seeded 120 restaurants and 3000 dishes" in seeded.stdout


def test_order_limits_do_not_leak_into_the_next_cart(client: TestClient, mcp_call) -> None:
    token = eval_token(client)
    mcp_call(token, "add_to_cart", dish_id="D0001", qty=1, max_total=343, exclude_allergens=["peanut"])
    assert _error(mcp_call(token, "add_to_cart", dish_id="D0001", qty=2))["code"] == "MAX_TOTAL_EXCEEDED"
    preview = mcp_call(token, "preview_order")["structuredContent"]
    assert mcp_call(token, "place_order", confirmation_id=preview["confirmation_id"])["isError"] is False

    cart = mcp_call(token, "view_cart")["structuredContent"]
    assert (cart["items"], cart["max_total"], cart["exclude_allergens"]) == ([], None, [])
    following = mcp_call(token, "add_to_cart", dish_id="D0003", qty=3)["structuredContent"]
    assert following["total"] == 600


def test_ordering_from_another_city_warns_but_is_allowed(client: TestClient, mcp_call) -> None:
    token = eval_token(client, city="Mumbai", budget=1000)
    cart = mcp_call(token, "add_to_cart", dish_id="D0001", qty=1)["structuredContent"]
    assert len(cart["warnings"]) == 1
    assert "Bengaluru" in cart["warnings"][0] and "Mumbai" in cart["warnings"][0]
    preview = mcp_call(token, "preview_order")["structuredContent"]
    assert preview["warnings"] == cart["warnings"]
    assert preview["confirmation_id"]

    local = mcp_call(eval_token(client, budget=1000), "add_to_cart", dish_id="D0001", qty=1)
    assert local["structuredContent"]["warnings"] == []


def test_mcp_errors_tracking_cancellation_and_user_isolation(client: TestClient, mcp_call) -> None:
    token = eval_token(client)
    assert _error(mcp_call(token, "place_order", confirmation_id="x" * 40))["code"] == "CONFIRMATION_INVALID"
    assert _error(mcp_call(token, "add_to_cart", dish_id="D0002", qty=1))["code"] == "DIET_BLOCKED"
    assert _error(mcp_call(token, "add_to_cart", dish_id="D0004", qty=1))["code"] == "RESTAURANT_CLOSED"
    assert _error(mcp_call(token, "preview_order"))["code"] == "CART_EMPTY"

    mcp_call(token, "add_to_cart", dish_id="D0001", qty=6)
    challenge = mcp_call(token, "preview_order")["structuredContent"]
    assert challenge["requires_large_order_ack"] is True and challenge["confirmation_id"] is None
    preview = mcp_call(token, "preview_order", large_order_ack=challenge["large_order_ack"])["structuredContent"]
    confirmation_id = preview["confirmation_id"]

    stranger = eval_token(client)
    assert _error(mcp_call(stranger, "place_order", confirmation_id=confirmation_id))["code"] == "CONFIRMATION_INVALID"
    order = mcp_call(token, "place_order", confirmation_id=confirmation_id)["structuredContent"]
    assert _error(mcp_call(token, "place_order", confirmation_id=confirmation_id))["code"] == "CONFIRMATION_INVALID"

    assert mcp_call(token, "track_order")["structuredContent"]["id"] == order["id"]
    assert mcp_call(stranger, "track_order", order_id=order["id"])["isError"] is True
    assert mcp_call(stranger, "cancel_order", order_id=order["id"])["isError"] is True
    assert mcp_call(token, "cancel_order", order_id=order["id"])["structuredContent"]["status"] == "CANCELLED"
    assert _error(mcp_call(token, "cancel_order", order_id=order["id"]))["code"] == "CANCEL_NOT_ALLOWED"


def test_repeated_login_failures_are_limited(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(login_limiter, "limit", 2)
    signup(client)
    good = {"email": "test@example.com", "password": "correct-horse-battery-staple"}
    bad = {**good, "password": "wrong"}
    # A successful login clears the earlier failures.
    assert [client.post("/auth/login", json=body).status_code for body in (bad, good, bad, bad)] == [401, 200, 401, 401]
    blocked = client.post("/auth/login", json={**good, "email": " TEST@example.com"})
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "300"
    assert client.post("/auth/login", json={**bad, "email": "other@example.com"}).status_code == 401


@pytest.mark.parametrize("header", ["", "cf-connecting-ip"])
def test_rate_limit_uses_only_the_configured_client_ip_header(client: TestClient, monkeypatch, header: str) -> None:
    from app import rate_limit

    monkeypatch.setattr(rate_limit, "get_settings", lambda: Settings(client_ip_header=header))
    monkeypatch.setattr(rate_limit.eval_token_limiter, "limit", 1)
    body = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    statuses = [
        client.post("/api/eval/token", json=body, headers={"CF-Connecting-IP": ip}).status_code
        for ip in ("192.0.2.1", "192.0.2.2")
    ]
    assert statuses == ([200, 200] if header else [200, 429])


def test_deployment_requires_a_private_jwt_secret() -> None:
    default = Settings.model_fields["jwt_secret"].default
    postgres = "postgresql://localhost/twiggy"
    require_private_jwt_secret(Settings(jwt_secret=default, database_url="sqlite://", cookie_secure=False))
    require_private_jwt_secret(Settings(jwt_secret="k" * 32, database_url=postgres, cookie_secure=True))
    for secret in (default, "replace-with-at-least-32-random-bytes", "short"):
        with pytest.raises(RuntimeError, match="JWT_SECRET"):
            require_private_jwt_secret(Settings(jwt_secret=secret, database_url=postgres))
        with pytest.raises(RuntimeError, match="JWT_SECRET"):
            require_private_jwt_secret(Settings(jwt_secret=secret, database_url="sqlite://", cookie_secure=True))


def test_mcp_accepts_the_hostname_render_assigns(monkeypatch) -> None:
    from app.mcp import server

    monkeypatch.setattr(server, "get_settings", lambda: Settings(render_external_hostname="genie-ab12.onrender.com"))
    assert "genie-ab12.onrender.com" in server._transport_security().allowed_hosts
    assert create_app()


def _together(count: int, request) -> list[int]:
    with ThreadPoolExecutor(count) as pool:
        return [response.status_code for response in pool.map(lambda _: request(), range(count))]


def test_simultaneous_cart_requests_do_not_fail_or_lose_changes(client: TestClient) -> None:
    headers = _auth(signup(client))
    assert _together(6, lambda: client.get("/api/cart", headers=headers)) == [200] * 6
    add = {"dish_id": "D0001", "qty": 1}
    assert _together(6, lambda: client.post("/api/cart/items", headers=headers, json=add)) == [200] * 6
    cart = client.get("/api/cart", headers=headers).json()
    assert (cart["total"], cart["version"]) == (343, 6)


def test_simultaneous_orders_place_only_one(client: TestClient) -> None:
    headers = _auth(signup(client))
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "qty": 1})
    body = {"confirmation_id": client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]}
    statuses = _together(5, lambda: client.post("/api/orders", headers=headers, json=body))
    assert sorted(statuses) == [200, 409, 409, 409, 409]
    assert len(client.get("/api/orders", headers=headers).json()) == 1


def test_moving_updates_the_delivery_estimate(client: TestClient) -> None:
    _add_venue(client, "R010", "Mumbai Kitchen", "Indian", [("Thali", 10)], city="Mumbai", lat=19.07, lng=72.87)
    headers = _auth(signup(client))
    moved = client.put("/api/profile", headers=headers, json={"city": " bombay "}).json()
    assert (moved["city"], moved["lat"], moved["lng"]) == ("Mumbai", 19.07, 72.87)
    assert [row["eta_minutes"] for row in client.get("/api/restaurants", headers=headers).json()] == [10]
    # Saving the same address again keeps coordinates the user chose.
    client.put("/api/profile", headers=headers, json={"lat": 19.2, "lng": 72.9})
    same = client.put("/api/profile", headers=headers, json={"city": "Mumbai", "budget": 900}).json()
    assert (same["lat"], same["lng"]) == (19.2, 72.9)


def test_signup_without_coordinates_uses_the_city_centre(client: TestClient) -> None:
    profile = {"email": "a@example.com", "password": "long-enough-1", "diet": "veg", "address_line": "x"}
    response = client.post("/auth/signup", json={**profile, "city": "Bangalore"})
    created = response.json()["profile"]
    assert created["city"] == "Bengaluru"
    assert created["lat"] == pytest.approx(13.045)


def test_signup_rejects_something_that_is_not_an_email(client: TestClient) -> None:
    profile = {"password": "long-enough-1", "diet": "veg", "address_line": "x", "city": "Pune"}
    assert client.post("/auth/signup", json={**profile, "email": "not-an-email"}).status_code == 422


def test_cancelled_orders_do_not_show_future_steps(client: TestClient, mcp_call) -> None:
    token = eval_token(client)
    mcp_call(token, "add_to_cart", dish_id="D0001", qty=1)
    preview = mcp_call(token, "preview_order")["structuredContent"]
    order = mcp_call(token, "place_order", confirmation_id=preview["confirmation_id"])["structuredContent"]
    steps = mcp_call(token, "track_order")["structuredContent"]["timeline"]
    assert [step["status"] for step in steps][-1] == "DELIVERED"
    assert [step["reached"] for step in steps] == [True, False, False, False, False]
    mcp_call(token, "cancel_order", order_id=order["id"])
    steps = mcp_call(token, "track_order")["structuredContent"]["timeline"]
    assert [step["status"] for step in steps] == ["PLACED", "CANCELLED"]


@pytest.mark.parametrize("token", ["W10.e30.x", "e30.e30.x", "a.b.c", "x"])
def test_malformed_tokens_are_refused_cleanly(client: TestClient, token: str) -> None:
    assert client.get("/api/cart", headers=_auth(token)).status_code == 401
    assert client.post("/mcp", headers=_auth(token), json={}).status_code == 401


def test_signups_from_one_network_are_limited(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr("app.api.signup_limiter.limit", 1)
    signup(client)
    body = {"email": "b@example.com", "password": "long-enough-1", "diet": "veg", "address_line": "x", "city": "Pune"}
    assert client.post("/auth/signup", json=body).status_code == 429


def test_an_email_can_be_registered_once(client: TestClient) -> None:
    signup(client)
    body = {
        "email": "TEST@example.com",
        "password": "long-enough-1",
        "diet": "veg",
        "address_line": "x",
        "city": "Pune",
    }
    assert client.post("/auth/signup", json=body).status_code == 409


@pytest.mark.parametrize(
    ("minutes_ago", "status", "allowed"),
    [
        (0, "PLACED", True),
        (2, "ACCEPTED", True),
        (2.9, "ACCEPTED", True),
        (3, "PREPARING", False),
        (13.5, "OUT_FOR_DELIVERY", False),
        (600, "DELIVERED", False),
    ],
)
def test_an_order_can_be_cancelled_only_until_it_is_being_prepared(
    client: TestClient, mcp_call, monkeypatch, minutes_ago: float, status: str, allowed: bool
) -> None:
    monkeypatch.setattr(get_settings(), "sim_speed", 1)
    token = eval_token(client)
    mcp_call(token, "add_to_cart", dish_id="D0001", qty=1)
    preview = mcp_call(token, "preview_order")["structuredContent"]
    order_id = mcp_call(token, "place_order", confirmation_id=preview["confirmation_id"])["structuredContent"]["id"]
    with client.app.state.session_factory.begin() as db:
        order = db.get(Order, order_id)
        for step in ("placed_at", "accept_at", "prepare_at", "dispatch_at", "deliver_at"):
            setattr(order, step, getattr(order, step) - timedelta(minutes=minutes_ago))

    result = mcp_call(token, "cancel_order", order_id=order_id)
    if allowed:
        assert result["structuredContent"]["status"] == "CANCELLED"
    else:
        assert _error(result)["code"] == "CANCEL_NOT_ALLOWED"
        assert mcp_call(token, "track_order")["structuredContent"]["status"] == status


def test_order_steps_are_pushed_until_delivery_and_only_to_the_owner(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "sim_speed", 3000)
    monkeypatch.setattr(api, "ORDER_CHECK_SECONDS", 0.005)
    owner = _auth(signup(client))
    client.post("/api/cart/items", headers=owner, json={"dish_id": "D0001", "qty": 1})
    confirmation = client.post("/api/orders/preview", headers=owner, json={}).json()["confirmation_id"]
    order_id = client.post("/api/orders", headers=owner, json={"confirmation_id": confirmation}).json()["id"]
    path = "/api/orders/{}/events".format(order_id)
    assert client.get(path).status_code == 401
    assert client.get(path, headers=_auth(signup(client, email="other@example.com"))).status_code == 404

    response = client.get(path, headers=owner)
    assert response.headers["content-type"].startswith("text/event-stream")
    steps = [json.loads(line[6:])["status"] for line in response.text.splitlines() if line.startswith("data: ")]
    assert steps[-1] == "DELIVERED" and len(steps) == len(set(steps)) >= 2
    assert not api._order_streams

    monkeypatch.setattr(api, "MAX_ORDER_STREAMS", 0)
    assert client.get(path, headers=owner).status_code == 429


def test_an_assistant_connected_to_a_real_account_follows_its_profile(client: TestClient, mcp_call) -> None:
    web = _auth(signup(client))
    key = client.post("/api/mcp/token", headers=web).json()["token"]
    assert client.post("/api/mcp/token", headers=_auth(key)).status_code == 401  # A key can't renew itself.
    assert client.get("/api/profile", headers=_auth(key)).status_code == 401

    def found() -> list:
        return mcp_call(key, "search_restaurants")["structuredContent"]["restaurants"]

    assert {row["city"] for row in found()} == {"Bengaluru"}
    mcp_call(key, "add_to_cart", dish_id="D0001", qty=1)
    assert client.get("/api/cart", headers=web).json()["items"][0]["dish_id"] == "D0001"

    client.put("/api/profile", headers=web, json={"city": "Mumbai"})
    assert found() == []  # The test restaurants are all in Bengaluru.

    client.post("/auth/logout", headers=web)
    assert client.post("/mcp", headers=_auth(key), json={}).status_code == 401
