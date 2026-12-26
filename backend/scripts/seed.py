import csv
import json
from pathlib import Path
from typing import Any

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal, engine
from app.models import Dish, Restaurant


def _records(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            return [dict(row) for row in csv.DictReader(source)]
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        for key in ("restaurants", "dishes", "data", "items"):
            if isinstance(raw.get(key), list):
                return raw[key]
    raise ValueError("{} must contain a JSON list or an object with a data list".format(path))


def _pick(row: dict[str, Any], *names: str, default: Any = None) -> Any:
    lowered = {str(key).lower(): value for key, value in row.items()}
    for name in names:
        if name.lower() in lowered and lowered[name.lower()] not in (None, ""):
            return lowered[name.lower()]
    return default


def _text(value: Any, default: str = "") -> str:
    return default if value is None else str(value).strip()


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (ValueError, TypeError):
        return default


def _float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (ValueError, TypeError):
        return default


def _bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return _text(value).lower() in {"1", "true", "yes", "y", "open"}


def _list_json(value: Any) -> str:
    if isinstance(value, list):
        values = value
    elif isinstance(value, str):
        try:
            values = json.loads(value)
        except json.JSONDecodeError:
            values = [part.strip() for part in value.replace(";", ",").split(",") if part.strip()]
    else:
        values = []
    return json.dumps([str(item).strip().lower() for item in values if str(item).strip()])


def _coordinate(row: dict[str, Any], axis: str) -> Any:
    value = _pick(row, axis, "latitude" if axis == "lat" else "longitude")
    location = _pick(row, "location", "coordinates")
    if value is None and isinstance(location, dict):
        value = location.get(axis) or location.get("latitude" if axis == "lat" else "longitude")
    return value


def _hours(row: dict[str, Any], side: str, default: str) -> str:
    value = _pick(row, "open_hours")
    if isinstance(value, str) and "-" in value:
        opening, closing = value.split("-", 1)
        return opening.strip() if side == "open" else closing.strip()
    names = ("opens", "open_time", "opening_time") if side == "open" else ("closes", "close_time", "closing_time")
    return _text(_pick(row, *names), default)


def load_dataset(data_dir: Path) -> tuple[list[dict], list[dict]]:
    restaurant_file = next(
        (data_dir / name for name in ("restaurants.json", "restaurants.csv") if (data_dir / name).exists()), None
    )
    dish_file = next((data_dir / name for name in ("dishes.json", "dishes.csv") if (data_dir / name).exists()), None)
    if not restaurant_file or not dish_file:
        raise FileNotFoundError("Expected restaurants.json/csv and dishes.json/csv in {}".format(data_dir))
    return _records(restaurant_file), _records(dish_file)


def _upsert(db: Session, model: type[Restaurant] | type[Dish], rows: list) -> None:
    # Load existing rows in one query: a lookup per row is very slow against a remote database.
    existing = {row.id: row for row in db.scalars(select(model))}
    for row in rows:
        if row.id in existing:
            db.merge(row)
        else:
            db.add(row)
    db.flush()


def seed(data_dir: Path) -> tuple[int, int]:
    if not inspect(engine).has_table(Restaurant.__tablename__):
        raise SystemExit("The database has no tables yet. Run `alembic upgrade head` first, then seed again.")
    restaurant_rows, dish_rows = load_dataset(data_dir)
    restaurants = []
    for row in restaurant_rows:
        restaurant_id = _pick(row, "id", "restaurant_id")
        if restaurant_id is None:
            raise ValueError("Restaurant row is missing id/restaurant_id")
        restaurants.append(
            Restaurant(
                id=_text(restaurant_id),
                name=_text(_pick(row, "name", "restaurant_name"), "Unknown restaurant"),
                city=_text(_pick(row, "city"), "Bengaluru"),
                cuisine=_text(_pick(row, "cuisine", "cuisines")),
                description=_text(_pick(row, "description")),
                lat=_float(_coordinate(row, "lat"), None),
                lng=_float(_coordinate(row, "lng"), None),
                rating=_float(_pick(row, "rating")),
                opens=_hours(row, "open", "00:00"),
                closes=_hours(row, "close", "23:59"),
                is_open=_bool(_pick(row, "is_open", "open"), True),
                price_band=_text(_pick(row, "price_band")),
            )
        )
    restaurant_ids = {restaurant.id for restaurant in restaurants}
    dishes = []
    for row in dish_rows:
        dish_id = _pick(row, "id", "dish_id")
        restaurant_id = _pick(row, "restaurant_id", "restaurant")
        if dish_id is None or restaurant_id is None:
            raise ValueError("Dish row is missing id/dish_id or restaurant_id")
        if _text(restaurant_id) not in restaurant_ids:
            raise ValueError("Dish {} refers to missing restaurant {}".format(dish_id, restaurant_id))
        veg_type = _text(_pick(row, "veg_type", "dietary_type", "type"), "veg").lower()
        if veg_type in {"non-veg", "non vegetarian", "non_veg"}:
            veg_type = "nonveg"
        dishes.append(
            Dish(
                id=_text(dish_id),
                restaurant_id=_text(restaurant_id),
                name=_text(_pick(row, "name", "dish_name"), "Unnamed dish"),
                veg_type=veg_type,
                jain_friendly=_bool(_pick(row, "jain_friendly", "jain")),
                spice_level=max(0, min(5, _int(_pick(row, "spice_level")))),
                allergens_json=_list_json(_pick(row, "allergens")),
                price=max(0, _int(_pick(row, "price", "price_inr"))),
                prep_minutes=max(1, _int(_pick(row, "prep_minutes", "preparation_time", "prep_time"), 20)),
                rating=_float(_pick(row, "rating")),
            )
        )
    with SessionLocal.begin() as db:
        # Merge by dataset id so rerunning a seed updates records without deleting users' orders.
        _upsert(db, Restaurant, restaurants)
        _upsert(db, Dish, dishes)
    return len(restaurants), len(dishes)


if __name__ == "__main__":
    configured = Path(get_settings().data_dir)
    count_restaurants, count_dishes = seed(configured)
    print("Seeded {} restaurants and {} dishes from {}".format(count_restaurants, count_dishes, configured))
