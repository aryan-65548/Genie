import hashlib
import hmac
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
import sqlalchemy as sa
from conftest import signup
from fastapi.testclient import TestClient

from app import payments
from app.config import Settings, get_settings
from app.models import Payment

SECRET = "test-secret"


class FakeRazorpay:
    """Answers the few Razorpay calls the app makes, and records them."""

    def __init__(self) -> None:
        self.orders: dict[str, dict] = {}
        self.payments: dict[str, dict] = {}
        self.refunds: list[str] = []
        self.down = False

    def pay(self, for_order: str, status: str = "captured", **changes: object) -> str:
        payment_id = "pay_{}".format(len(self.payments) + 1)
        details = {"id": payment_id, "order_id": for_order, "currency": "INR", "status": status}
        self.payments[payment_id] = {**details, "amount": self.orders[for_order]["amount"], **changes}
        return payment_id

    def request(self, method: str, url: str, **options: object) -> httpx.Response:
        assert options["auth"] == ("rzp_test_key", SECRET)
        if self.down:
            raise httpx.ConnectError("down")
        path, body = url.removeprefix(payments.RAZORPAY_URL), options["json"]
        if (method, path) == ("POST", "/orders"):
            order_id = "order_{}".format(len(self.orders) + 1)
            self.orders[order_id] = body
            return httpx.Response(200, json={"id": order_id})
        kind, name, *action = path.strip("/").split("/")
        if kind == "orders":
            return httpx.Response(200, json={"items": [p for p in self.payments.values() if p["order_id"] == name]})
        payment = self.payments[name]
        if action == ["capture"]:
            assert body["amount"] == payment["amount"]
            payment["status"] = "captured"
        if action == ["refund"]:
            assert len(options["headers"]["X-Refund-Idempotency"]) >= 10
            self.refunds.append(name)
        return httpx.Response(200, json=payment)


@pytest.fixture
def razorpay(monkeypatch: pytest.MonkeyPatch) -> FakeRazorpay:
    fake = FakeRazorpay()
    monkeypatch.setattr(payments.httpx, "request", fake.request)
    settings = get_settings().model_copy(update={"razorpay_key_id": "rzp_test_key", "razorpay_key_secret": SECRET})
    monkeypatch.setattr(payments, "get_settings", lambda: settings)
    return fake


@pytest.fixture
def headers(client: TestClient) -> dict:
    return {"Authorization": "Bearer " + signup(client)}


def _confirm(client: TestClient, headers: dict, qty: int = 1) -> str:
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "qty": qty})
    return client.post("/api/orders/preview", headers=headers, json={}).json()["confirmation_id"]


def _start(client: TestClient, headers: dict, qty: int = 1) -> dict:
    body = {"confirmation_id": _confirm(client, headers, qty)}
    response = client.post("/api/payments", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _verify(client: TestClient, headers: dict, started: dict, paid: str, signature: str | None = None):
    signed = "{}|{}".format(started["gateway_order_id"], paid).encode()
    body = {
        "gateway_payment_id": paid,
        "signature": signature or hmac.new(SECRET.encode(), signed, hashlib.sha256).hexdigest(),
    }
    return client.post("/api/payments/{}/verify".format(started["payment_id"]), headers=headers, json=body)


def _orders(client: TestClient, headers: dict) -> list[dict]:
    return client.get("/api/orders", headers=headers).json()


def _cart(client: TestClient, headers: dict) -> dict:
    return client.get("/api/cart", headers=headers).json()


def test_paying_places_the_order_and_empties_the_cart(client, headers, razorpay) -> None:
    started = _start(client, headers, qty=2)
    assert (started["amount"], started["currency"], started["key_id"]) == (68600, "INR", "rzp_test_key")
    assert SECRET not in str(started)
    assert _orders(client, headers) == [] and _cart(client, headers)["total"] == 686
    response = _verify(client, headers, started, razorpay.pay(started["gateway_order_id"]))
    order = client.get("/api/orders/" + response.json()["order_id"], headers=headers).json()
    assert (order["status"], order["total"], order["payment"]) == ("PLACED", 686, "PAID")
    assert (order["restaurant"], order["address"]) == ("Test Kitchen", "Test address")
    assert order["items"] == [{"name": "Plain Dosa", "qty": 2, "price": 343}]
    assert [step["status"] for step in order["timeline"] if step["reached"]] == ["PLACED"]
    assert _cart(client, headers)["items"] == []


def test_authorized_payment_is_captured_first(client, headers, razorpay) -> None:
    started = _start(client, headers)
    paid = razorpay.pay(started["gateway_order_id"], status="authorized")
    assert _verify(client, headers, started, paid).status_code == 200
    assert razorpay.payments[paid]["status"] == "captured"


def test_a_forged_signature_orders_nothing(client, headers, razorpay) -> None:
    started = _start(client, headers)
    paid = razorpay.pay(started["gateway_order_id"])
    for signature in ("0" * 64, "é"):
        assert _verify(client, headers, started, paid, signature).status_code == 400
    assert _orders(client, headers) == []


@pytest.mark.parametrize(
    "changes", [{"status": "failed"}, {"status": "created"}, {"amount": 100}, {"currency": "USD"}, {"order_id": "x"}]
)
def test_only_a_full_captured_payment_counts(client, headers, razorpay, changes) -> None:
    started = _start(client, headers)
    paid = razorpay.pay(started["gateway_order_id"], **changes)
    assert _verify(client, headers, started, paid).status_code == 409
    assert _orders(client, headers) == [] and _cart(client, headers)["total"] == 343


def test_reporting_one_payment_many_times_makes_one_order(client, headers, razorpay) -> None:
    started = _start(client, headers)
    paid = razorpay.pay(started["gateway_order_id"])
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda _: _verify(client, headers, started, paid), range(6)))
    assert {result.status_code for result in results} == {200}
    assert len({result.json()["order_id"] for result in results}) == 1
    assert len(_orders(client, headers)) == 1


def test_a_payment_belongs_to_its_user(client, headers, razorpay) -> None:
    started = _start(client, headers)
    other = {"Authorization": "Bearer " + signup(client, email="other@example.com")}
    paid = razorpay.pay(started["gateway_order_id"])
    assert _verify(client, other, started, paid).status_code == 404
    assert client.post("/api/payments/recover", headers=other).json() == {"order_ids": []}


def test_the_order_is_what_was_paid_for_even_if_the_cart_changed(client, headers, razorpay) -> None:
    started = _start(client, headers)
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "qty": 3})
    assert _verify(client, headers, started, razorpay.pay(started["gateway_order_id"])).status_code == 200
    assert _orders(client, headers)[0]["total"] == 343
    assert _cart(client, headers)["total"] == 1029


def test_a_payment_finished_after_the_browser_closed_is_recovered(client, headers, razorpay) -> None:
    started = _start(client, headers)
    assert client.post("/api/payments/recover", headers=headers).json() == {"order_ids": []}
    razorpay.pay(started["gateway_order_id"], status="failed")
    razorpay.pay(started["gateway_order_id"])
    assert len(client.post("/api/payments/recover", headers=headers).json()["order_ids"]) == 1
    assert client.post("/api/payments/recover", headers=headers).json() == {"order_ids": []}
    assert len(_orders(client, headers)) == 1


def test_paying_again_for_a_paid_cart_returns_the_order_instead(client, headers, razorpay) -> None:
    razorpay.pay(_start(client, headers)["gateway_order_id"])
    again = _start(client, headers)
    assert set(again) == {"order_id"} and len(razorpay.orders) == 1


def test_a_confirmation_cannot_be_both_paid_and_ordered(client, headers, razorpay) -> None:
    body = {"confirmation_id": _confirm(client, headers)}
    assert client.post("/api/payments", headers=headers, json=body).status_code == 201
    assert client.post("/api/orders", headers=headers, json=body).status_code == 409
    assert client.post("/api/payments", headers=headers, json=body).status_code == 409


def test_gateway_outage_keeps_the_cart(client, headers, razorpay) -> None:
    body = {"confirmation_id": _confirm(client, headers)}
    razorpay.down = True
    assert client.post("/api/payments", headers=headers, json=body).status_code == 502
    assert _cart(client, headers)["total"] == 343
    razorpay.down = False
    assert "payment_id" in _start(client, headers)


def test_cancelling_a_paid_order_refunds_it_once(client, headers, razorpay) -> None:
    started = _start(client, headers)
    paid = razorpay.pay(started["gateway_order_id"])
    order_id = _verify(client, headers, started, paid).json()["order_id"]
    razorpay.down = True
    assert client.post("/api/orders/{}/cancel".format(order_id), headers=headers).status_code == 200
    assert _orders(client, headers)[0]["payment"] == "REFUND_DUE"
    razorpay.down = False
    for _ in range(2):
        client.post("/api/payments/recover", headers=headers)
    assert razorpay.refunds == [paid]
    order = _orders(client, headers)[0]
    assert (order["status"], order["payment"]) == ("CANCELLED", "REFUNDED")


def test_cash_orders_are_unchanged(client, headers, razorpay) -> None:
    placed = client.post("/api/orders", headers=headers, json={"confirmation_id": _confirm(client, headers)}).json()
    assert _orders(client, headers)[0]["payment"] == "ON_DELIVERY"
    assert client.post("/api/orders/{}/cancel".format(placed["id"]), headers=headers).status_code == 200
    assert razorpay.refunds == []


@pytest.mark.parametrize("key", ["", "rzp_live_key"])
def test_real_money_keys_are_never_used(client, headers, monkeypatch, key: str) -> None:
    monkeypatch.setattr(
        payments, "get_settings", lambda: Settings(_env_file=None, razorpay_key_id=key, razorpay_key_secret="s")
    )
    assert client.get("/api/payments/config", headers=headers).json() == {"enabled": False}
    body = {"confirmation_id": _confirm(client, headers)}
    assert client.post("/api/payments", headers=headers, json=body).status_code == 503
    # The confirmation is still good for paying on delivery.
    assert client.post("/api/orders", headers=headers, json=body).status_code == 200


def test_refund_is_not_repeated_when_razorpay_already_made_it(client, headers, razorpay, monkeypatch) -> None:
    started = _start(client, headers)
    order_id = _verify(client, headers, started, razorpay.pay(started["gateway_order_id"])).json()["order_id"]
    error = {"error": {"description": "The payment has been fully refunded already"}}
    monkeypatch.setattr(payments.httpx, "request", lambda *_, **__: httpx.Response(400, json=error))
    client.post("/api/orders/{}/cancel".format(order_id), headers=headers)
    with client.app.state.session_factory() as db:
        assert db.scalar(sa.select(Payment.status)) == "REFUNDED"


def _alembic(url: str, *arguments: str) -> None:
    """In its own process, because the app fixes its database when it is imported and must not reach a real one."""
    subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=Path(__file__).parent.parent,
        env={**os.environ, "DATABASE_URL": url},
        check=True,
        capture_output=True,
    )


def test_upgrade_keeps_existing_chats(tmp_path: Path) -> None:
    url = "sqlite:///{}".format(tmp_path / "old.db")
    _alembic(url, "upgrade", "0003_genie_chat")
    engine = sa.create_engine(url)
    add_user = (
        "INSERT INTO users (id,email,password_hash,token_version,is_eval,created_at)"
        " VALUES ('{0}','{0}@x.in','!',0,0,'2026-12-26 10:00:00')"
    )
    add_turn = (
        "INSERT INTO chat_turns (user_id,user_text,reply,steps_json,created_at)"
        " VALUES ('u1','{}','ok','[]','2026-12-26 10:00:00')"
    )
    with engine.begin() as db:
        for user in ("u1", "u2"):
            db.execute(sa.text(add_user.format(user)))
        db.execute(sa.text("INSERT INTO chat_sessions VALUES ('u1','[\"peanut\"]','jain',300,NULL)"))
        for text in ("spicy dosa", "yes"):
            db.execute(sa.text(add_turn.format(text)))
    _alembic(url, "upgrade", "head")
    with engine.connect() as db:
        columns = "user_id,title,exclude_allergens_json,diet,max_total,id"
        chats = db.execute(sa.text("SELECT {} FROM conversations".format(columns))).all()
        assert [tuple(chat[:5]) for chat in chats] == [("u1", "spicy dosa", '["peanut"]', "jain", 300)]
        turns = db.execute(sa.text("SELECT conversation_id,user_text FROM chat_turns ORDER BY id")).all()
        assert [tuple(turn) for turn in turns] == [(chats[0].id, "spicy dosa"), (chats[0].id, "yes")]
    engine.dispose()
    _alembic(url, "check")
    _alembic(url, "downgrade", "0003_genie_chat")
