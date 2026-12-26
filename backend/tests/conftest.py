import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import List, Optional

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import rate_limit
from app.db import Base, SessionLocal, _database_url, get_db
from app.main import create_app
from app.models import Dish, Restaurant


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    # TEST_DATABASE_URL must name a disposable database: its tables are dropped after every test.
    test_url = os.environ.get("TEST_DATABASE_URL")
    if test_url:
        engine = create_engine(_database_url(test_url))
    else:
        # A file, unlike a shared in-memory connection, lets simultaneous requests behave as they really do.
        engine = create_engine("sqlite:///{}".format(tmp_path / "test.db"), connect_args={"check_same_thread": False})
    for limiter in vars(rate_limit).values():
        if isinstance(limiter, rate_limit.RateLimiter):
            limiter.clear()
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine)

    with session_factory.begin() as db:
        db.add_all(
            [
                Restaurant(
                    id="R001",
                    name="Test Kitchen",
                    city="Bengaluru",
                    cuisine="South Indian",
                    rating=4.7,
                    is_open=True,
                    opens="00:00",
                    closes="23:59",
                    lat=13.04,
                    lng=77.61,
                ),
                Restaurant(
                    id="R002",
                    name="Closed Kitchen",
                    city="Bengaluru",
                    cuisine="Indian",
                    rating=4.2,
                    is_open=False,
                    opens="00:00",
                    closes="23:59",
                    lat=13.05,
                    lng=77.62,
                ),
                Dish(
                    id="D0001",
                    restaurant_id="R001",
                    name="Plain Dosa",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=1,
                    allergens_json="[]",
                    price=343,
                    prep_minutes=10,
                    rating=4.1,
                ),
                Dish(
                    id="D0002",
                    restaurant_id="R001",
                    name="Chicken Curry",
                    veg_type="nonveg",
                    jain_friendly=False,
                    spice_level=3,
                    allergens_json="[]",
                    price=450,
                    prep_minutes=20,
                    rating=4.0,
                ),
                Dish(
                    id="D0003",
                    restaurant_id="R001",
                    name="Peanut Chaat",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=3,
                    allergens_json='["peanut"]',
                    price=200,
                    prep_minutes=10,
                    rating=4.0,
                ),
                Dish(
                    id="D0004",
                    restaurant_id="R002",
                    name="Closed Dosa",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=1,
                    allergens_json="[]",
                    price=250,
                    prep_minutes=10,
                    rating=4.1,
                ),
            ]
        )

    # MCP tools and the agent open their own sessions, so point those at the test database too.
    original_bind = SessionLocal.kw["bind"]
    SessionLocal.configure(bind=engine)
    app = create_app()
    app.state.session_factory = session_factory

    def override_db() -> Iterator:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    SessionLocal.configure(bind=original_bind)
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def mcp_call(client: TestClient) -> Callable[..., dict]:
    """Call an MCP tool over HTTP."""

    def call(token: str, name: str, **arguments: object) -> dict:
        response = client.post(
            "/mcp",
            headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2025-11-25",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
        )
        assert response.status_code == 200, response.text
        data = next(line.removeprefix("data: ") for line in response.text.splitlines() if line.startswith("data: "))
        return json.loads(data)["result"]

    return call


def eval_token(client: TestClient, **profile: object) -> str:
    payload = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500, **profile}
    response = client.post("/api/eval/token", json=payload)
    assert response.status_code == 200, response.text
    return response.json()["token"]


def signup(
    client: TestClient, diet: str = "veg", allergens: Optional[List[str]] = None, email: str = "test@example.com"
) -> str:
    response = client.post(
        "/auth/signup",
        json={
            "email": email,
            "password": "correct-horse-battery-staple",
            "diet": diet,
            "allergens": allergens or [],
            "city": "Bengaluru",
            "address_line": "Test address",
            "budget": 500,
            "lat": 13.04,
            "lng": 77.61,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["token"]
