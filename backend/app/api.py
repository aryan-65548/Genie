import json
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import create_token, decode_token, get_current_user, hash_password, new_user_id, verify_password
from app.config import get_settings
from app.db import get_db
from app.domain import (
    add_cart_item,
    cancel_user_order,
    cart_snapshot,
    dish_block_reason,
    eta_minutes,
    json_list,
    place_confirmed_order,
    preview_cart_order,
    restaurant_is_accepting,
    update_order_status,
)
from app.models import Confirmation, Dish, Order, Profile, Restaurant, User
from app.schemas import (
    AddCartInput,
    LoginInput,
    PlaceOrderInput,
    PreviewOrderInput,
    ProfileInput,
    ProfileUpdate,
    SignupInput,
)

router = APIRouter()

_EVAL_RATE_WINDOW_SECONDS = 60
_EVAL_RATE_LIMIT = 120
_eval_requests: Dict[str, Deque[float]] = defaultdict(deque)
_eval_requests_lock = threading.Lock()


def _profile_out(profile: Profile) -> dict:
    return {
        "city": profile.city,
        "address_line": profile.address_line,
        "diet": profile.diet,
        "allergens": json_list(profile.allergens_json),
        "budget": profile.budget,
        "lat": profile.lat,
        "lng": profile.lng,
    }


def _create_user(db: Session, email: str, password: str, data: ProfileInput, is_eval: bool = False) -> User:
    user = User(id=new_user_id(), email=email.lower().strip(), password_hash=hash_password(password), is_eval=is_eval)
    profile = Profile(
        user_id=user.id,
        city=data.city.strip(),
        address_line=data.address_line,
        diet=data.diet,
        allergens_json=json.dumps(data.allergens),
        budget=data.budget,
        lat=data.lat,
        lng=data.lng,
    )
    # Eval users have no address field. Use a deterministic city-centre approximation from seeded venues.
    if is_eval and profile.lat is None and profile.lng is None:
        coordinates = db.execute(
            select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(
                func.lower(Restaurant.city) == data.city.lower().strip(),
                Restaurant.lat.is_not(None),
                Restaurant.lng.is_not(None),
            )
        ).one()
        profile.lat, profile.lng = coordinates[0], coordinates[1]
    db.add_all([user, profile])
    return user


def _set_refresh_cookie(response: Response, user: User) -> None:
    settings = get_settings()
    response.set_cookie(
        "twiggy_refresh",
        create_token(user, "refresh"),
        max_age=settings.refresh_token_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/auth",
    )


@router.post("/auth/signup", status_code=201)
def signup(payload: SignupInput, response: Response, db: Session = Depends(get_db)) -> dict:
    user = _create_user(db, payload.email, payload.password, payload)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, detail="Email already registered") from exc
    _set_refresh_cookie(response, user)
    return {"token": create_token(user, "web"), "profile": _profile_out(user.profile)}


@router.post("/auth/login")
def login(payload: LoginInput, response: Response, db: Session = Depends(get_db)) -> dict:
    user = db.scalar(select(User).where(User.email == payload.email.lower().strip()))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, detail="Invalid email or password")
    _set_refresh_cookie(response, user)
    return {"token": create_token(user, "web"), "profile": _profile_out(user.profile)}


@router.post("/auth/refresh")
def refresh(
    response: Response, twiggy_refresh: Optional[str] = Cookie(default=None), db: Session = Depends(get_db)
) -> dict:
    if not twiggy_refresh:
        raise HTTPException(401, detail="Refresh cookie required")
    payload = decode_token(twiggy_refresh, audience="refresh")
    user = db.get(User, payload.get("sub"))
    if not user or user.token_version != payload.get("ver"):
        raise HTTPException(401, detail="Refresh token revoked")
    _set_refresh_cookie(response, user)
    return {"token": create_token(user, "web")}


@router.post("/auth/logout", status_code=204)
def logout(response: Response, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Response:
    user.token_version += 1
    db.commit()
    response.delete_cookie("twiggy_refresh", path="/auth", httponly=True, samesite="lax")
    response.status_code = 204
    return response


@router.get("/api/profile")
def get_profile(user: User = Depends(get_current_user)) -> dict:
    return _profile_out(user.profile)


@router.put("/api/profile")
def update_profile(
    payload: ProfileUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    patch = payload.model_dump(exclude_unset=True, exclude_none=True)
    for key, value in patch.items():
        if key == "diet" and value is not None:
            value = value.lower().strip()
            if value not in {"veg", "jain", "eggetarian", "nonveg"}:
                raise HTTPException(422, detail="Unsupported diet")
        if key == "allergens" and value is not None:
            value = sorted({item.strip().lower() for item in value if item.strip()})
            key = "allergens_json"
            value = json.dumps(value)
        setattr(user.profile, key, value)
    db.query(Confirmation).filter(Confirmation.user_id == user.id, Confirmation.used_at.is_(None)).delete()
    db.commit()
    db.refresh(user.profile)
    return _profile_out(user.profile)


@router.post("/api/eval/token")
def eval_token(payload: ProfileInput, request: Request, db: Session = Depends(get_db)) -> dict:
    ip_address = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _eval_requests_lock:
        if len(_eval_requests) > 1000:
            for key, stale_bucket in list(_eval_requests.items()):
                while stale_bucket and now - stale_bucket[0] >= _EVAL_RATE_WINDOW_SECONDS:
                    stale_bucket.popleft()
                if not stale_bucket:
                    _eval_requests.pop(key, None)
        bucket = _eval_requests[ip_address]
        while bucket and now - bucket[0] >= _EVAL_RATE_WINDOW_SECONDS:
            bucket.popleft()
        if len(bucket) >= _EVAL_RATE_LIMIT:
            raise HTTPException(
                429,
                detail={
                    "code": "RATE_LIMITED",
                    "message": "Too many eval tokens requested from this IP. Try again shortly.",
                },
                headers={"Retry-After": str(_EVAL_RATE_WINDOW_SECONDS)},
            )
        bucket.append(now)
    # Unique synthetic identity ensures each call returns an independent test user.
    user = _create_user(
        db, "eval-{}@twiggy.invalid".format(secrets.token_hex(12)), secrets.token_urlsafe(24), payload, True
    )
    db.commit()
    return {"token": create_token(user, "mcp")}


@router.get("/api/restaurants")
def search_restaurants(
    q: Optional[str] = None,
    cuisine: Optional[str] = None,
    veg: Optional[bool] = None,
    max_price: Optional[int] = Query(default=None, ge=0),
    min_rating: Optional[float] = Query(default=None, ge=0, le=5),
    max_eta: Optional[int] = Query(default=None, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[dict]:
    statement = select(Restaurant).where(func.lower(Restaurant.city) == user.profile.city.lower())
    if q:
        statement = statement.where(func.lower(Restaurant.name).contains(q.lower()))
    if cuisine:
        statement = statement.where(func.lower(Restaurant.cuisine).contains(cuisine.lower()))
    if min_rating is not None:
        statement = statement.where(Restaurant.rating >= min_rating)
    result = []
    for restaurant in db.scalars(statement.order_by(Restaurant.rating.desc())).all():
        dishes = db.scalars(select(Dish).where(Dish.restaurant_id == restaurant.id)).all()
        eligible = [dish for dish in dishes if dish_block_reason(dish, user.profile) is None]
        if veg is True:
            eligible = [dish for dish in eligible if dish.veg_type.lower() == "veg"]
        if veg is False:
            eligible = [dish for dish in eligible if dish.veg_type.lower() != "veg"]
        if max_price is not None:
            eligible = [dish for dish in eligible if dish.price <= max_price]
        if not eligible:
            continue
        quickest_dish = min(eligible, key=lambda dish: dish.prep_minutes)
        eta = eta_minutes(restaurant, [quickest_dish], user.profile)
        if max_eta is not None and eta > max_eta:
            continue
        result.append(
            {
                "id": restaurant.id,
                "name": restaurant.name,
                "city": restaurant.city,
                "cuisine": restaurant.cuisine,
                "rating": restaurant.rating,
                "is_open": restaurant_is_accepting(restaurant),
                "eta_minutes": eta,
                "matching_dishes": [
                    {
                        "id": d.id,
                        "name": d.name,
                        "veg_type": d.veg_type,
                        "price": d.price,
                        "rating": d.rating,
                        "spice_level": d.spice_level,
                    }
                    for d in eligible[:10]
                ],
            }
        )
    return result


@router.get("/api/restaurants/{restaurant_id}/menu")
def get_menu(restaurant_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    restaurant = db.get(Restaurant, restaurant_id)
    if not restaurant:
        raise HTTPException(404, detail="Restaurant not found")
    dishes = db.scalars(select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.name)).all()
    return {
        "restaurant": {
            "id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "rating": restaurant.rating,
            "is_open": restaurant_is_accepting(restaurant),
        },
        "dishes": [
            {
                "id": d.id,
                "restaurant_id": d.restaurant_id,
                "name": d.name,
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "spice_level": d.spice_level,
                "allergens": json_list(d.allergens_json),
                "price": d.price,
                "prep_minutes": d.prep_minutes,
                "rating": d.rating,
                "allowed": dish_block_reason(d, user.profile) is None,
                "blocked_reason": dish_block_reason(d, user.profile),
            }
            for d in dishes
        ],
    }


@router.get("/api/cart")
def view_cart(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    value = cart_snapshot(db, user)
    db.commit()
    return value


@router.post("/api/cart/items")
def add_to_cart(payload: AddCartInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return add_cart_item(db, user, payload.dish_id, payload.qty, payload.replace_cart)


@router.post("/api/orders/preview")
def preview_order(
    payload: PreviewOrderInput = PreviewOrderInput(),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    return preview_cart_order(db, user, payload.large_order_ack)


@router.post("/api/orders")
def place_order(
    payload: PlaceOrderInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> dict:
    return place_confirmed_order(db, user, payload.confirmation_id)


@router.get("/api/orders")
def list_orders(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[dict]:
    orders = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc())).all()
    result = []
    for order in orders:
        update_order_status(order)
        result.append(
            {
                "id": order.id,
                "status": order.status,
                "total": order.total,
                "placed_at": order.placed_at.isoformat() + "Z",
            }
        )
    db.commit()
    return result


@router.get("/api/orders/{order_id}")
def track_order(order_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if not order:
        raise HTTPException(404, detail="Order not found")
    status = update_order_status(order)
    db.commit()
    return {
        "id": order.id,
        "status": status,
        "total": order.total,
        "timeline": [
            {"status": "PLACED", "at": order.placed_at.isoformat() + "Z"},
            {"status": "ACCEPTED", "at": order.accept_at.isoformat() + "Z"},
            {"status": "PREPARING", "at": order.prepare_at.isoformat() + "Z"},
            {"status": "OUT_FOR_DELIVERY", "at": order.dispatch_at.isoformat() + "Z"},
            {"status": "DELIVERED", "at": order.deliver_at.isoformat() + "Z"},
        ],
    }


@router.post("/api/orders/{order_id}/cancel")
def cancel_order(order_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return cancel_user_order(db, user, order_id)
