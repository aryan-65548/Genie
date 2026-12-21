import base64
import hashlib
import hmac
import json
import math
import secrets
from datetime import datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth import new_user_id
from app.config import get_settings
from app.models import Cart, CartItem, Confirmation, Dish, Order, OrderItem, Profile, Restaurant, User


def json_list(value: str) -> list[str]:
    try:
        result = json.loads(value)
        return [str(item).lower() for item in result] if isinstance(result, list) else []
    except (TypeError, json.JSONDecodeError):
        return []


def dish_block_reason(dish: Dish, profile: Profile) -> Optional[str]:
    diet = profile.diet.lower()
    kind = dish.veg_type.lower()
    if diet == "veg" and kind != "veg":
        return "DIET_BLOCKED"
    if diet == "jain" and (kind != "veg" or not dish.jain_friendly):
        return "DIET_BLOCKED"
    if diet == "eggetarian" and kind not in {"veg", "egg", "eggetarian"}:
        return "DIET_BLOCKED"
    allergens = set(json_list(profile.allergens_json))
    if allergens.intersection(json_list(dish.allergens_json)):
        return "ALLERGEN_BLOCKED"
    return None


def assert_orderable(dish: Dish, profile: Profile, restaurant: Restaurant) -> None:
    if not restaurant_is_accepting(restaurant):
        raise HTTPException(
            409, detail={"code": "RESTAURANT_CLOSED", "message": "This restaurant is not accepting orders."}
        )
    reason = dish_block_reason(dish, profile)
    if reason:
        raise HTTPException(
            409, detail={"code": reason, "message": "This dish does not meet the profile's diet or allergen rules."}
        )


def restaurant_is_accepting(restaurant: Restaurant) -> bool:
    if not restaurant.is_open:
        return False
    if not get_settings().enforce_open_hours:
        return True
    try:
        now = datetime.now(ZoneInfo("Asia/Kolkata")).time()
        start = datetime.strptime(restaurant.opens, "%H:%M").time()
        end = datetime.strptime(restaurant.closes, "%H:%M").time()
        return (start <= now <= end) if start <= end else (now >= start or now <= end)
    except ValueError:
        return restaurant.is_open


def distance_km(a_lat: float, a_lng: float, b_lat: float, b_lng: float) -> float:
    radius = 6371.0
    d_lat = math.radians(b_lat - a_lat)
    d_lng = math.radians(b_lng - a_lng)
    value = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(a_lat)) * math.cos(math.radians(b_lat)) * math.sin(d_lng / 2) ** 2
    )
    return radius * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def eta_minutes(restaurant: Restaurant, dishes: list[Dish], profile: Profile) -> int:
    prep = max((dish.prep_minutes for dish in dishes), default=20)
    if restaurant.lat is None or restaurant.lng is None or profile.lat is None or profile.lng is None:
        travel = 20
    else:
        road_km = distance_km(restaurant.lat, restaurant.lng, profile.lat, profile.lng) * 1.3
        travel = math.ceil(road_km / 20 * 60)
    return prep + travel


def get_or_create_cart(db: Session, user_id: str) -> Cart:
    cart = db.get(Cart, user_id)
    if cart is None:
        cart = Cart(user_id=user_id, version=0)
        db.add(cart)
        db.flush()
    return cart


def cart_snapshot(db: Session, user: User) -> dict[str, Any]:
    cart = get_or_create_cart(db, user.id)
    pairs = db.execute(
        select(CartItem, Dish).join(Dish, Dish.id == CartItem.dish_id).where(CartItem.user_id == user.id)
    ).all()
    items = [
        {
            "dish_id": dish.id,
            "name": dish.name,
            "qty": item.qty,
            "unit_price": dish.price,
            "subtotal": dish.price * item.qty,
        }
        for item, dish in pairs
    ]
    restaurant = db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    dishes = [dish for _, dish in pairs]
    total = sum(item["subtotal"] for item in items)
    return {
        "restaurant_id": cart.restaurant_id,
        "items": items,
        "total": total,
        "eta_minutes": eta_minutes(restaurant, dishes, user.profile) if restaurant else 0,
        "version": cart.version,
    }


def check_cart(db: Session, user: User) -> tuple[Cart, Restaurant, list[tuple[CartItem, Dish]], int]:
    cart = get_or_create_cart(db, user.id)
    pairs = db.execute(
        select(CartItem, Dish).join(Dish, Dish.id == CartItem.dish_id).where(CartItem.user_id == user.id)
    ).all()
    if not pairs or not cart.restaurant_id:
        raise HTTPException(409, detail={"code": "CART_EMPTY", "message": "Add an item before previewing the order."})
    restaurant = db.get(Restaurant, cart.restaurant_id)
    if not restaurant or not restaurant_is_accepting(restaurant):
        raise HTTPException(
            409, detail={"code": "RESTAURANT_CLOSED", "message": "This restaurant is not accepting orders."}
        )
    total = 0
    for item, dish in pairs:
        assert_orderable(dish, user.profile, restaurant)
        total += item.qty * dish.price
    return cart, restaurant, pairs, total


def update_order_status(order: Order, now: Optional[datetime] = None) -> str:
    if order.status == "CANCELLED":
        return order.status
    now = now or datetime.utcnow()
    if now >= order.deliver_at:
        order.status = "DELIVERED"
    elif now >= order.dispatch_at:
        order.status = "OUT_FOR_DELIVERY"
    elif now >= order.prepare_at:
        order.status = "PREPARING"
    elif now >= order.accept_at:
        order.status = "ACCEPTED"
    return order.status


def confirmation_hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode()).hexdigest()


def create_large_order_ack(user: User, cart: Cart, total: int) -> str:
    payload = json.dumps(
        {"sub": user.id, "version": cart.version, "total": total, "exp": int(datetime.utcnow().timestamp()) + 600},
        separators=(",", ":"),
    ).encode()
    body = base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")
    signature = hmac.new(get_settings().jwt_secret.encode(), body.encode(), hashlib.sha256).digest()
    return "{}.{}".format(body, base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii"))


def verify_large_order_ack(token: str, user: User, cart: Cart, total: int) -> bool:
    try:
        body, signature = token.split(".")
        expected = (
            base64.urlsafe_b64encode(
                hmac.new(get_settings().jwt_secret.encode(), body.encode(), hashlib.sha256).digest()
            )
            .rstrip(b"=")
            .decode("ascii")
        )
        if not hmac.compare_digest(signature, expected):
            return False
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return (
            payload.get("sub") == user.id
            and payload.get("version") == cart.version
            and payload.get("total") == total
            and payload.get("exp", 0) > int(datetime.utcnow().timestamp())
        )
    except (ValueError, TypeError, json.JSONDecodeError):
        return False


def create_confirmation(db: Session, user: User, cart: Cart, total: int) -> tuple[str, datetime]:
    raw = secrets.token_urlsafe(32)
    expires = datetime.utcnow() + timedelta(seconds=get_settings().confirmation_ttl_seconds)
    db.add(
        Confirmation(
            token_hash=confirmation_hash(raw),
            user_id=user.id,
            cart_version=cart.version,
            total=total,
            expires_at=expires,
        )
    )
    return raw, expires


def add_cart_item(db: Session, user: User, dish_id: str, qty: int, replace_cart: bool = False) -> dict[str, Any]:
    dish = db.get(Dish, dish_id)
    if not dish:
        raise HTTPException(404, detail="Dish not found")
    restaurant = db.get(Restaurant, dish.restaurant_id)
    cart = get_or_create_cart(db, user.id)
    existing = db.scalar(select(CartItem).where(CartItem.user_id == user.id, CartItem.dish_id == dish.id))
    if qty == 0:
        if existing:
            db.delete(existing)
            cart.version += 1
            db.query(Confirmation).filter(Confirmation.user_id == user.id, Confirmation.used_at.is_(None)).delete()
            db.flush()
            if not db.scalar(select(CartItem.id).where(CartItem.user_id == user.id).limit(1)):
                cart.restaurant_id = None
        db.commit()
        return cart_snapshot(db, user)
    if not restaurant_is_accepting(restaurant):
        raise HTTPException(
            409, detail={"code": "RESTAURANT_CLOSED", "message": "This restaurant is not accepting orders."}
        )
    assert_orderable(dish, user.profile, restaurant)
    if cart.restaurant_id and cart.restaurant_id != dish.restaurant_id:
        if not replace_cart:
            raise HTTPException(
                409,
                detail={
                    "code": "CART_RESTAURANT_MISMATCH",
                    "message": "Cart already contains another restaurant.",
                    "hint": "Set replace_cart=true to clear it.",
                },
            )
        db.query(CartItem).filter(CartItem.user_id == user.id).delete()
        existing = None
    cart.restaurant_id = dish.restaurant_id
    if existing:
        existing.qty = qty
    else:
        db.add(CartItem(user_id=user.id, dish_id=dish.id, qty=qty))
    cart.version += 1
    db.query(Confirmation).filter(Confirmation.user_id == user.id, Confirmation.used_at.is_(None)).delete()
    db.commit()
    return cart_snapshot(db, user)


def preview_cart_order(db: Session, user: User, large_order_ack: Optional[str] = None) -> dict[str, Any]:
    cart, restaurant, pairs, total = check_cart(db, user)
    if total > 2000 and not verify_large_order_ack(large_order_ack or "", user, cart, total):
        return {
            "requires_large_order_ack": True,
            "large_order_ack": create_large_order_ack(user, cart, total),
            "total": total,
            "message": "Please review and acknowledge this order above ₹2,000.",
        }
    raw_id, expires = create_confirmation(db, user, cart, total)
    db.commit()
    return {
        "confirmation_id": raw_id,
        "expires_at": expires.isoformat() + "Z",
        "total": total,
        "restaurant": restaurant.name,
        "budget_warning": total > user.profile.budget,
        "items": [
            {
                "dish_id": dish.id,
                "name": dish.name,
                "qty": item.qty,
                "unit_price": dish.price,
                "subtotal": dish.price * item.qty,
            }
            for item, dish in pairs
        ],
    }


def place_confirmed_order(db: Session, user: User, raw_confirmation_id: str) -> dict[str, Any]:
    token_hash = confirmation_hash(raw_confirmation_id)
    confirmation = db.scalar(select(Confirmation).where(Confirmation.token_hash == token_hash).with_for_update())
    now = datetime.utcnow()
    if not confirmation or confirmation.user_id != user.id or confirmation.used_at or confirmation.expires_at <= now:
        raise HTTPException(
            409,
            detail={"code": "CONFIRMATION_INVALID", "message": "Confirmation is missing, expired, or already used."},
        )
    cart, restaurant, pairs, total = check_cart(db, user)
    if cart.version != confirmation.cart_version or total != confirmation.total:
        raise HTTPException(
            409, detail={"code": "CART_CHANGED", "message": "Cart changed after preview. Preview again."}
        )
    # A conditional write claims this confirmation once, including on SQLite where FOR UPDATE is ignored.
    claim = db.execute(
        update(Confirmation)
        .where(
            Confirmation.token_hash == token_hash,
            Confirmation.user_id == user.id,
            Confirmation.used_at.is_(None),
            Confirmation.expires_at > now,
            Confirmation.cart_version == cart.version,
            Confirmation.total == total,
        )
        .values(used_at=now)
    )
    if claim.rowcount != 1:
        raise HTTPException(
            409,
            detail={"code": "CONFIRMATION_INVALID", "message": "Confirmation is missing, expired, or already used."},
        )
    speed = max(get_settings().sim_speed, 0.01)
    prep = max((dish.prep_minutes for _, dish in pairs), default=20)
    accept_at = now + timedelta(seconds=60 / speed)
    prepare_at = accept_at + timedelta(seconds=120 / speed)
    dispatch_at = prepare_at + timedelta(minutes=prep / speed)
    eta = eta_minutes(restaurant, [dish for _, dish in pairs], user.profile)
    deliver_at = max(dispatch_at, now + timedelta(minutes=eta / speed))
    order = Order(
        id=new_user_id(),
        user_id=user.id,
        restaurant_id=restaurant.id,
        status="PLACED",
        total=total,
        address_snapshot=user.profile.address_line,
        placed_at=now,
        accept_at=accept_at,
        prepare_at=prepare_at,
        dispatch_at=dispatch_at,
        deliver_at=deliver_at,
    )
    db.add(order)
    db.flush()
    for item, dish in pairs:
        db.add(OrderItem(order_id=order.id, dish_id=dish.id, name=dish.name, price=dish.price, qty=item.qty))
    db.query(CartItem).filter(CartItem.user_id == user.id).delete()
    cart.restaurant_id = None
    cart.version += 1
    db.commit()
    return {"id": order.id, "status": "PLACED", "total": total, "placed_at": now.isoformat() + "Z"}


def cancel_user_order(db: Session, user: User, order_id: str) -> dict[str, str]:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id).with_for_update())
    if not order:
        raise HTTPException(404, detail="Order not found")
    update_order_status(order)
    if order.status not in {"PLACED", "ACCEPTED"}:
        raise HTTPException(
            409, detail={"code": "CANCEL_NOT_ALLOWED", "message": "Only placed or accepted orders can be cancelled."}
        )
    order.status = "CANCELLED"
    order.cancelled_at = datetime.utcnow()
    db.commit()
    return {"id": order.id, "status": order.status}
