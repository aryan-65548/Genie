import json
import logging
import threading
import time

import pytest
from conftest import eval_token, signup
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from app import web
from app.db import SessionLocal, get_db


def test_responses_carry_browser_protections_and_a_request_id(client: TestClient) -> None:
    first, second = client.get("/api/profile"), client.get("/api/profile")
    assert first.headers["x-request-id"] != second.headers["x-request-id"]
    assert first.headers["x-content-type-options"] == "nosniff"
    assert first.headers["cache-control"] == "no-store"
    policy = first.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in policy and "script-src 'self' https://*.razorpay.com" in policy
    assert "strict-transport-security" not in first.headers  # Local development has no HTTPS.
    assert "content-security-policy" not in client.get("/docs").headers


def test_large_bodies_are_refused_with_or_without_a_stated_size(client: TestClient) -> None:
    headers = {"Authorization": "Bearer " + signup(client), "Content-Type": "application/json"}
    big = b'{"message": "' + b"a" * web.MAX_BODY_BYTES + b'"}'
    assert client.post("/api/orders/preview", content=big, headers=headers).status_code == 413
    pieces = (big[i : i + 65536] for i in range(0, len(big), 65536))
    assert client.post("/api/orders/preview", content=pieces, headers=headers).status_code == 413


def test_a_crash_is_logged_but_not_shown(
    client: TestClient, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise RuntimeError("private detail")

    monkeypatch.setattr(logging.getLogger("app"), "propagate", True)  # So that caplog sees it.
    client.app.dependency_overrides[get_db] = broken
    response = client.post("/auth/login?hint=hidden", json={"email": "a@b.in", "password": "secret-word"})
    assert response.status_code == 500
    assert "private detail" not in response.text
    lines = [json.loads(web.JsonFormatter().format(record)) for record in caplog.records if record.name == "app.web"]
    crash = next(line for line in lines if "error" in line)
    assert "private detail" in crash["error"]
    assert crash["request_id"] == response.headers["x-request-id"]
    request = next(line for line in lines if line["message"] == "request")
    assert (request["path"], request["status"]) == ("/auth/login", 500)
    assert "secret-word" not in str(lines) and "hidden" not in str(lines)


def test_ready_reports_the_database_and_health_does_not(client: TestClient) -> None:
    assert client.get("/ready").json() == {"status": "ready"}

    class Down:
        def execute(self, *_: object) -> None:
            raise OperationalError("SELECT 1", {}, Exception("down"))

    client.app.dependency_overrides[get_db] = Down
    assert client.get("/ready").status_code == 503
    assert client.get("/health").status_code == 200


def test_long_answers_are_compressed(client: TestClient) -> None:
    response = client.get("/openapi.json", headers={"Accept-Encoding": "gzip"})
    assert response.headers["content-encoding"] == "gzip"


def test_listing_orders_takes_the_same_queries_however_many_there_are(client: TestClient) -> None:
    headers = {"Authorization": "Bearer " + signup(client)}
    engine = SessionLocal.kw["bind"]
    counts = []

    def count(*_: object) -> None:
        counts[-1] += 1

    for expected in (1, 5):
        while len(client.get("/api/orders", headers=headers).json()) < expected:
            client.post("/api/cart/items", json={"dish_id": "D0001", "qty": 1}, headers=headers)
            preview = client.post("/api/orders/preview", json={}, headers=headers).json()
            order = {"confirmation_id": preview["confirmation_id"]}
            assert client.post("/api/orders", json=order, headers=headers).status_code == 200
        counts.append(0)
        event.listen(engine, "before_cursor_execute", count)
        orders = client.get("/api/orders", headers=headers).json()
        event.remove(engine, "before_cursor_execute", count)
        assert [order["items"][0]["name"] for order in orders] == ["Plain Dosa"] * expected
    # Reading also saves a status that has moved on, so only the reads are compared.
    assert counts[0] == counts[1]


def test_a_slow_mcp_login_check_does_not_hold_up_others(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.mcp import auth

    token, original = eval_token(client), auth._user_for_token
    checking = threading.Event()

    def slow(value: str) -> str:
        checking.set()
        time.sleep(1)
        return original(value)

    monkeypatch.setattr(auth, "_user_for_token", slow)
    call = threading.Thread(
        target=client.post, args=("/mcp",), kwargs={"headers": {"Authorization": "Bearer " + token}}
    )
    call.start()
    assert checking.wait(5)
    started = time.perf_counter()
    assert client.get("/health").status_code == 200
    assert time.perf_counter() - started < 0.5
    call.join()


def test_login_works_as_hard_for_an_unknown_email(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import api

    checked = []
    monkeypatch.setattr(api, "verify_password", lambda password, encoded: checked.append(encoded) or False)
    assert client.post("/auth/login", json={"email": "nobody@x.in", "password": "x"}).status_code == 401
    assert checked == [api.NO_USER_HASH]


def test_hashed_files_are_cached_for_good_and_pages_are_not(tmp_path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abc.js").write_text("1")
    (tmp_path / "index.html").write_text("<p>hi")
    files = TestClient(web.WebApp(directory=tmp_path, html=True))
    assert "immutable" in files.get("/assets/index-abc.js").headers["cache-control"]
    assert files.get("/").headers["cache-control"] == "no-cache"


def test_our_logs_are_written_once() -> None:
    web.configure_logging()
    web.configure_logging()
    assert len(logging.getLogger("app").handlers) == 1
    assert not logging.getLogger("app").propagate
