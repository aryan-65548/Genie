import base64
import hashlib
import hmac
import json
import math
import re
import secrets
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.allergens import normalize_allergens, untracked_allergens
from app.auth import new_user_id
from app.config import get_settings
from app.db import insert_if_missing
from app.models import Cart, CartItem, Confirmation, Dish, Order, OrderItem, Payment, Profile, Restaurant, User

BUDGET_WARNING = "Cart is above your default budget."


def json_list(value: str) -> list[str]:
    try:
        result = json.loads(value)
        return [str(item).lower() for item in result] if isinstance(result, list) else []
    except (TypeError, json.JSONDecodeError):
        return []


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower())


def _has_all_words(needles: list[str], text: str) -> bool:
    """Match whole numbers and word beginnings, allowing for a simple plural in the search."""
    words = _words(text)

    def found(needle: str) -> bool:
        if needle.isdigit():
            return needle in words
        forms = [needle]
        if len(needle) > 4 and needle.endswith("ies"):
            forms.append(needle[:-3] + "y")
        elif len(needle) > 3 and needle.endswith("s"):
            forms.append(needle[:-1])
        return any(word.startswith(form) for word in words for form in forms)

    return all(found(needle) for needle in needles)


def allergen_warnings(profile: Profile, exclude_allergens: list[str] | None = None) -> list[str]:
    untracked = untracked_allergens(json_list(profile.allergens_json) + (exclude_allergens or []))
    if not untracked:
        return []
    return [
        "Dishes are not tagged for: {}. Only dishes with it in their name are blocked, "
        "so check with the restaurant before ordering.".format(", ".join(untracked))
    ]


def dish_block_reason(dish: Dish, profile: Profile, exclude_allergens: list[str] | None = None) -> Optional[str]:
    diet = profile.diet.lower()
    kind = dish.veg_type.lower()
    if diet == "veg" and kind != "veg":
        return "DIET_BLOCKED"
    if diet == "jain" and (kind != "veg" or not dish.jain_friendly):
        return "DIET_BLOCKED"
    if diet == "eggetarian" and kind not in {"veg", "egg", "eggetarian"}:
        return "DIET_BLOCKED"
    avoided = json_list(profile.allergens_json) + (exclude_allergens or [])
    if set(normalize_allergens(avoided)).intersection(json_list(dish.allergens_json)):
        return "ALLERGEN_BLOCKED"
    if any(_has_all_words(_words(name), dish.name) for name in untracked_allergens(avoided)):
        return "ALLERGEN_BLOCKED"
    return None


def assert_orderable(
    dish: Dish, profile: Profile, restaurant: Restaurant, exclude_allergens: list[str] | None = None
) -> None:
    if not restaurant_is_accepting(restaurant):
        raise HTTPException(
            409, detail={"code": "RESTAURANT_CLOSED", "message": "This restaurant is not accepting orders."}
        )
    reason = dish_block_reason(dish, profile, exclude_allergens)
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
        insert_if_missing(db, Cart, user_id=user_id, version=0, exclude_allergens_json="[]")
        cart = db.get_one(Cart, user_id)
    return cart


def lock_cart(db: Session, user_id: str) -> Cart:
    """Hold the user's cart until commit, so simultaneous changes and orders take turns."""
    get_or_create_cart(db, user_id)
    # A write takes the lock on both PostgreSQL and SQLite, where SELECT ... FOR UPDATE does nothing.
    db.execute(update(Cart).where(Cart.user_id == user_id).values(version=Cart.version))
    return db.get_one(Cart, user_id, populate_existing=True)


def set_default_location(db: Session, profile: Profile) -> None:
    """Without coordinates, estimate delivery from the middle of the city's restaurants."""
    profile.lat, profile.lng = db.execute(
        select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(
            func.lower(Restaurant.city) == profile.city.lower()
        )
    ).one()


def menu_for_user(
    db: Session, user: User, restaurant_id: str, exclude_allergens: list[str] | None = None
) -> dict[str, Any]:
    exclude_allergens = normalize_allergens(exclude_allergens or [])
    restaurant = db.get(Restaurant, restaurant_id)
    if not restaurant:
        raise HTTPException(404, detail="Restaurant not found")
    dishes = db.scalars(select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.name)).all()
    allowed = [dish for dish in dishes if dish_block_reason(dish, user.profile, exclude_allergens) is None]
    quickest = sorted(allowed, key=lambda dish: dish.prep_minutes)[:1]
    return {
        "restaurant": {
            "id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "rating": restaurant.rating,
            "is_open": restaurant_is_accepting(restaurant),
            "eta_minutes": eta_minutes(restaurant, quickest, user.profile),
        },
        "warnings": allergen_warnings(user.profile, exclude_allergens),
        "dishes": [
            {
                "id": dish.id,
                "restaurant_id": dish.restaurant_id,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "spice_level": dish.spice_level,
                "allergens": json_list(dish.allergens_json),
                "price": dish.price,
                "prep_minutes": dish.prep_minutes,
                "rating": dish.rating,
                "allowed": dish_block_reason(dish, user.profile, exclude_allergens) is None,
                "blocked_reason": dish_block_reason(dish, user.profile, exclude_allergens),
            }
            for dish in dishes
        ],
    }


def _matching_menus(
    restaurants: Sequence[Restaurant], menus: dict[str, list[Dish]], query: str
) -> dict[str, list[Dish]]:
    """Keep dishes matching by dish name, or a whole menu when the restaurant itself matches."""
    needles = _words(query)
    result = {}
    for restaurant in restaurants:
        menu = menus[restaurant.id]
        named = [dish for dish in menu if _has_all_words(needles, dish.name)]
        venue_matches = _has_all_words(needles, "{} {}".format(restaurant.name, restaurant.cuisine))
        result[restaurant.id] = named or (menu if venue_matches else [])
    if any(result.values()):
        return result
    # Mixed queries such as "south indian dosa" describe both the venue and the dish.
    return {
        restaurant.id: [
            dish
            for dish in menus[restaurant.id]
            if _has_all_words(needles, "{} {} {}".format(dish.name, restaurant.name, restaurant.cuisine))
        ]
        for restaurant in restaurants
    }


def search_restaurant_cards(
    db: Session,
    user: User,
    *,
    query: str | None = None,
    cuisine: str | None = None,
    veg: bool | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: list[str] | None = None,
) -> list[dict[str, Any]]:
    exclude_allergens = normalize_allergens(exclude_allergens or [])
    statement = select(Restaurant).where(func.lower(Restaurant.city) == user.profile.city.lower())
    if cuisine:
        statement = statement.where(func.lower(Restaurant.cuisine).contains(cuisine.lower().strip()))
    if min_rating is not None:
        statement = statement.where(Restaurant.rating >= min_rating)

    result = []
    restaurants = db.scalars(statement.order_by(Restaurant.rating.desc(), Restaurant.name)).all()
    menus: dict[str, list[Dish]] = {restaurant.id: [] for restaurant in restaurants}
    for dish in db.scalars(select(Dish).where(Dish.restaurant_id.in_(list(menus)))).all():
        menus[dish.restaurant_id].append(dish)
    if query and _words(query):
        menus = _matching_menus(restaurants, menus, query)
    for restaurant in restaurants:
        dishes = menus[restaurant.id]
        eligible = [dish for dish in dishes if dish_block_reason(dish, user.profile, exclude_allergens) is None]
        if veg is True:
            eligible = [dish for dish in eligible if dish.veg_type.lower() == "veg"]
        elif veg is False:
            eligible = [dish for dish in eligible if dish.veg_type.lower() != "veg"]
        if max_price is not None:
            eligible = [dish for dish in eligible if dish.price <= max_price]
        if min_spice is not None:
            eligible = [dish for dish in eligible if dish.spice_level >= min_spice]
        if max_spice is not None:
            eligible = [dish for dish in eligible if dish.spice_level <= max_spice]
        if max_eta is not None:
            eligible = [dish for dish in eligible if eta_minutes(restaurant, [dish], user.profile) <= max_eta]
        if not eligible:
            continue
        eligible.sort(key=lambda dish: (-dish.rating, dish.prep_minutes, dish.price, dish.name))
        quickest = min(eligible, key=lambda dish: dish.prep_minutes)
        eta = eta_minutes(restaurant, [quickest], user.profile)
        result.append(
            {
                "id": restaurant.id,
                "name": restaurant.name,
                "city": restaurant.city,
                "cuisine": restaurant.cuisine,
                "rating": restaurant.rating,
                "is_open": restaurant_is_accepting(restaurant),
                "eta_minutes": eta,
                "price_from": min(dish.price for dish in eligible),
                "matching_dishes": [
                    {
                        "id": dish.id,
                        "name": dish.name,
                        "veg_type": dish.veg_type,
                        "price": dish.price,
                        "rating": dish.rating,
                        "spice_level": dish.spice_level,
                    }
                    for dish in eligible[:10]
                ],
            }
        )
    return result


def cart_warnings(user: User, cart: Cart, restaurant: Restaurant | None, dishes: list[Dish], total: int) -> list[str]:
    warnings = allergen_warnings(user.profile, json_list(cart.exclude_allergens_json))
    if total > user.profile.budget:
        warnings.append(BUDGET_WARNING)
    if restaurant and restaurant.city.lower() != user.profile.city.lower():
        warnings.append(
            "This restaurant is in {}, but your profile city is {}. Estimated delivery is {} minutes.".format(
                restaurant.city, user.profile.city, eta_minutes(restaurant, dishes, user.profile)
            )
        )
    return warnings


def cart_snapshot(db: Session, user: User) -> dict[str, Any]:
    cart = get_or_create_cart(db, user.id)
    pairs = db.execute(
        select(CartItem, Dish)
        .join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.user_id == user.id)
        .order_by(CartItem.id)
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
        "exclude_allergens": json_list(cart.exclude_allergens_json),
        "max_total": cart.max_total,
        "warnings": cart_warnings(user, cart, restaurant, dishes, total),
    }


def check_cart(db: Session, user: User) -> tuple[Cart, Restaurant, list[tuple[CartItem, Dish]], int]:
    cart = get_or_create_cart(db, user.id)
    pairs = db.execute(
        select(CartItem, Dish)
        .join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.user_id == user.id)
        .order_by(CartItem.id)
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
        assert_orderable(dish, user.profile, restaurant, json_list(cart.exclude_allergens_json))
        total += item.qty * dish.price
    if cart.max_total is not None and total > cart.max_total:
        raise HTTPException(
            409,
            detail={"code": "MAX_TOTAL_EXCEEDED", "message": "Cart total exceeds the limit saved on this cart."},
        )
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


def add_cart_item(
    db: Session,
    user: User,
    dish_id: str,
    qty: int,
    replace_cart: bool = False,
    exclude_allergens: list[str] | None = None,
    max_total: int | None = None,
) -> dict[str, Any]:
    exclude_allergens = normalize_allergens(exclude_allergens or [])
    dish = db.get(Dish, dish_id)
    if not dish:
        raise HTTPException(404, detail="Dish not found")
    restaurant = db.get(Restaurant, dish.restaurant_id)
    cart = lock_cart(db, user.id)
    existing = db.scalar(select(CartItem).where(CartItem.user_id == user.id, CartItem.dish_id == dish.id))
    if qty == 0:
        if existing:
            db.delete(existing)
            cart.version += 1
            db.query(Confirmation).filter(Confirmation.user_id == user.id, Confirmation.used_at.is_(None)).delete()
            db.flush()
            if not db.scalar(select(CartItem.id).where(CartItem.user_id == user.id).limit(1)):
                cart.restaurant_id = None
                cart.exclude_allergens_json = "[]"
                cart.max_total = None
        db.commit()
        return cart_snapshot(db, user)
    if not restaurant_is_accepting(restaurant):
        raise HTTPException(
            409, detail={"code": "RESTAURANT_CLOSED", "message": "This restaurant is not accepting orders."}
        )
    saved_exclusions = set(json_list(cart.exclude_allergens_json))
    effective_exclusions = saved_exclusions | set(exclude_allergens)
    assert_orderable(dish, user.profile, restaurant, sorted(effective_exclusions))
    effective_max_total = (
        min(value for value in (cart.max_total, max_total) if value is not None)
        if (cart.max_total is not None or max_total is not None)
        else None
    )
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
        current_total = 0
    else:
        current_total = sum(
            item.qty * item_dish.price
            for item, item_dish in db.execute(
                select(CartItem, Dish).join(Dish, Dish.id == CartItem.dish_id).where(CartItem.user_id == user.id)
            ).all()
        )
    proposed_total = current_total - (existing.qty * dish.price if existing else 0) + qty * dish.price
    if effective_max_total is not None and proposed_total > effective_max_total:
        raise HTTPException(
            409,
            detail={"code": "MAX_TOTAL_EXCEEDED", "message": "Adding this quantity would exceed the cart total limit."},
        )
    cart.restaurant_id = dish.restaurant_id
    cart.exclude_allergens_json = json.dumps(sorted(effective_exclusions))
    cart.max_total = effective_max_total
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
    warnings = cart_warnings(user, cart, restaurant, [dish for _, dish in pairs], total)
    if total > 2000 and not verify_large_order_ack(large_order_ack or "", user, cart, total):
        return {
            "requires_large_order_ack": True,
            "large_order_ack": create_large_order_ack(user, cart, total),
            "total": total,
            "message": "Please review and acknowledge this order above ₹2,000.",
            "warnings": warnings,
        }
    raw_id, expires = create_confirmation(db, user, cart, total)
    db.commit()
    return {
        "confirmation_id": raw_id,
        "expires_at": expires.isoformat() + "Z",
        "total": total,
        "restaurant": restaurant.name,
        "budget_warning": total > user.profile.budget,
        "warnings": warnings,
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


def claim_confirmation(
    db: Session, user: User, raw_confirmation_id: str
) -> tuple[Cart, Restaurant, list[tuple[CartItem, Dish]], int]:
    """Use up a confirmation and return the cart it was given for. The caller commits."""
    token_hash = confirmation_hash(raw_confirmation_id)
    lock_cart(db, user.id)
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
    return cart, restaurant, pairs, total


def order_snapshot(
    user: User, restaurant: Restaurant, pairs: list[tuple[CartItem, Dish]], total: int
) -> dict[str, Any]:
    """Everything needed to create the order later exactly as it was confirmed."""
    dishes = [dish for _, dish in pairs]
    return {
        "restaurant_id": restaurant.id,
        "address": user.profile.address_line,
        "total": total,
        "prep_minutes": max((dish.prep_minutes for dish in dishes), default=20),
        "eta_minutes": eta_minutes(restaurant, dishes, user.profile),
        "items": [
            {"dish_id": dish.id, "name": dish.name, "price": dish.price, "qty": item.qty} for item, dish in pairs
        ],
    }


def create_order(db: Session, user: User, snapshot: dict[str, Any]) -> Order:
    """Create an order that starts now. The caller commits."""
    now = datetime.utcnow()
    speed = max(get_settings().sim_speed, 0.01)
    accept_at = now + timedelta(seconds=60 / speed)
    prepare_at = accept_at + timedelta(seconds=120 / speed)
    dispatch_at = prepare_at + timedelta(minutes=snapshot["prep_minutes"] / speed)
    order = Order(
        id=new_user_id(),
        user_id=user.id,
        restaurant_id=snapshot["restaurant_id"],
        status="PLACED",
        total=snapshot["total"],
        address_snapshot=snapshot["address"],
        placed_at=now,
        accept_at=accept_at,
        prepare_at=prepare_at,
        dispatch_at=dispatch_at,
        deliver_at=max(dispatch_at, now + timedelta(minutes=snapshot["eta_minutes"] / speed)),
    )
    db.add(order)
    db.flush()
    db.add_all(OrderItem(order_id=order.id, **item) for item in snapshot["items"])
    return order


def empty_cart(db: Session, cart: Cart) -> None:
    db.query(CartItem).filter(CartItem.user_id == cart.user_id).delete()
    # Limits belong to the order just placed, not to the next cart.
    cart.restaurant_id = None
    cart.exclude_allergens_json = "[]"
    cart.max_total = None
    cart.version += 1


def place_confirmed_order(db: Session, user: User, raw_confirmation_id: str) -> dict[str, Any]:
    cart, restaurant, pairs, total = claim_confirmation(db, user, raw_confirmation_id)
    order = create_order(db, user, order_snapshot(user, restaurant, pairs, total))
    empty_cart(db, cart)
    db.commit()
    return {"id": order.id, "status": "PLACED", "total": total, "placed_at": order.placed_at.isoformat() + "Z"}


def cancel_user_order(db: Session, user: User, order_id: str) -> dict[str, str]:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id).with_for_update())
    if not order:
        raise HTTPException(404, detail="Order not found")
    update_order_status(order)
    if order.status not in {"PLACED", "ACCEPTED"}:
        message = {
            "CANCELLED": "This order is already cancelled.",
            "DELIVERED": "This order has been delivered, so it can't be cancelled.",
        }.get(order.status, "The restaurant has started preparing this order, so it can't be cancelled.")
        raise HTTPException(409, detail={"code": "CANCEL_NOT_ALLOWED", "message": message})
    order.status = "CANCELLED"
    order.cancelled_at = datetime.utcnow()
    payment = db.scalar(select(Payment).where(Payment.order_id == order.id, Payment.status == "PAID"))
    if payment:
        payment.status = "REFUND_DUE"
    result = {"id": order.id, "status": order.status}
    # The cancellation and the debt are saved together; the refund itself can be retried.
    db.commit()
    if payment:
        from app.payments import send_refund  # Imported here because payments builds on this module.

        send_refund(db, payment)
    return result


def order_cards(db: Session, orders: Sequence[Order]) -> list[dict[str, Any]]:
    """Orders as the web app shows them, loaded together rather than one by one."""
    ids = [order.id for order in orders]
    names = dict(
        db.execute(
            select(Restaurant.id, Restaurant.name).where(Restaurant.id.in_({order.restaurant_id for order in orders}))
        ).all()
    )
    payments = dict(db.execute(select(Payment.order_id, Payment.status).where(Payment.order_id.in_(ids))).all())
    items: dict[str, list[dict[str, Any]]] = {order_id: [] for order_id in ids}
    for item in db.scalars(select(OrderItem).where(OrderItem.order_id.in_(ids)).order_by(OrderItem.id)):
        items[item.order_id].append({"name": item.name, "qty": item.qty, "price": item.price})
    return [
        {
            "id": order.id,
            "status": update_order_status(order),
            "total": order.total,
            "placed_at": order.placed_at.isoformat() + "Z",
            "timeline": order_timeline(order),
            "restaurant": names.get(order.restaurant_id, ""),
            "address": order.address_snapshot,
            "items": items[order.id],
            # Paid orders say how far the money got; the rest are paid for on delivery.
            "payment": payments.get(order.id, "ON_DELIVERY"),
        }
        for order in orders
    ]


def usual_orders(
    db: Session, user: User, restaurant: str | None = None, exclude_allergens: list[str] | None = None
) -> dict[str, Any]:
    """What this user keeps ordering, most often first and always with the latest, checked against today's menu, prices and food profile."""
    exclude_allergens = normalize_allergens(exclude_allergens or [])
    orders = db.scalars(
        select(Order)
        .where(Order.user_id == user.id, Order.status != "CANCELLED")
        .order_by(Order.placed_at.desc())
        .limit(50)
    ).all()
    ordered: dict[str, list[OrderItem]] = {order.id: [] for order in orders}
    for item in db.scalars(select(OrderItem).where(OrderItem.order_id.in_(ordered)).order_by(OrderItem.id)):
        ordered[item.order_id].append(item)
    venue_ids = {order.restaurant_id for order in orders}
    venues = {row.id: row for row in db.scalars(select(Restaurant).where(Restaurant.id.in_(venue_ids)))}
    dish_ids = {item.dish_id for items in ordered.values() for item in items}
    dishes = {dish.id: dish for dish in db.scalars(select(Dish).where(Dish.id.in_(dish_ids)))}

    # The same dishes in the same quantities count as the same order.
    groups: dict[tuple, list[Order]] = {}
    for order in orders:
        venue = venues.get(order.restaurant_id)
        # Models sometimes send an id where a name belongs.
        if venue and (not restaurant or restaurant == venue.id or _has_all_words(_words(restaurant), venue.name)):
            basket = frozenset((item.dish_id, item.qty) for item in ordered[order.id])
            groups.setdefault((order.restaurant_id, basket), []).append(order)

    # Groups start in order of their latest order, and sorting keeps that order between equals.
    by_recency = list(groups.items())
    chosen = sorted(by_recency, key=lambda group: -len(group[1]))[:3]
    if by_recency and by_recency[0] not in chosen:
        chosen[-1] = by_recency[0]  # "Same as last time" always needs the latest one.
    usuals = []
    for (venue_id, _), same in chosen:
        items = []
        for item in ordered[same[0].id]:
            dish = dishes.get(item.dish_id)
            reason = dish_block_reason(dish, user.profile, exclude_allergens) if dish else "NO_LONGER_SOLD"
            items.append(
                {
                    "dish_id": item.dish_id,
                    "name": dish.name if dish else item.name,
                    "qty": item.qty,
                    "unit_price": dish.price if dish else item.price,
                    "allowed": reason is None,
                    "blocked_reason": reason,
                }
            )
        usuals.append(
            {
                "restaurant_id": venue_id,
                "restaurant": venues[venue_id].name,
                "is_open": restaurant_is_accepting(venues[venue_id]),
                "times_ordered": len(same),
                "last_ordered_at": same[0].placed_at.isoformat() + "Z",
                "items": items,
                "total": sum(item["unit_price"] * item["qty"] for item in items if item["allowed"]),
            }
        )
    return {"usuals": usuals, "warnings": allergen_warnings(user.profile, exclude_allergens)}


def order_timeline(order: Order) -> list[dict[str, Any]]:
    """Past and expected steps, marked by whether each was reached. A cancelled order keeps only past steps."""
    now = datetime.utcnow()
    steps = [
        ("PLACED", order.placed_at),
        ("ACCEPTED", order.accept_at),
        ("PREPARING", order.prepare_at),
        ("OUT_FOR_DELIVERY", order.dispatch_at),
        ("DELIVERED", order.deliver_at),
    ]
    if order.cancelled_at:
        steps = [step for step in steps if step[1] <= order.cancelled_at] + [("CANCELLED", order.cancelled_at)]
    return [{"status": status, "at": at.isoformat() + "Z", "reached": at <= now} for status, at in steps]


def track_user_order(db: Session, user: User, order_id: str | None = None) -> dict[str, Any]:
    statement = select(Order).where(Order.user_id == user.id)
    if order_id:
        statement = statement.where(Order.id == order_id)
    else:
        statement = statement.order_by(Order.placed_at.desc()).limit(1)
    order = db.scalar(statement)
    if not order:
        raise HTTPException(404, detail="Order not found")
    status = update_order_status(order)
    db.commit()
    return {
        "id": order.id,
        "status": status,
        "total": order.total,
        "placed_at": order.placed_at.isoformat() + "Z",
        "timeline": order_timeline(order),
    }
