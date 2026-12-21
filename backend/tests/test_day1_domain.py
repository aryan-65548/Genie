from datetime import datetime, timedelta
from pathlib import Path

from app.domain import update_order_status
from app.models import Order
from scripts.seed import load_dataset


def test_order_status_uses_saved_transition_times() -> None:
    placed = datetime(2026, 12, 22, 10, 0, 0)
    order = Order(
        status="PLACED",
        placed_at=placed,
        accept_at=placed + timedelta(minutes=1),
        prepare_at=placed + timedelta(minutes=3),
        dispatch_at=placed + timedelta(minutes=20),
        deliver_at=placed + timedelta(minutes=35),
    )
    assert update_order_status(order, placed) == "PLACED"
    assert update_order_status(order, placed + timedelta(minutes=1)) == "ACCEPTED"
    assert update_order_status(order, placed + timedelta(minutes=3)) == "PREPARING"
    assert update_order_status(order, placed + timedelta(minutes=20)) == "OUT_FOR_DELIVERY"
    assert update_order_status(order, placed + timedelta(minutes=35)) == "DELIVERED"


def test_seed_importer_reads_full_supplied_dataset() -> None:
    restaurants, dishes = load_dataset(Path("data"))
    assert len(restaurants) == 120
    assert len(dishes) == 3000
