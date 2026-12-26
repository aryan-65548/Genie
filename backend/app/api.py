import json
import secrets
import time
from collections import Counter
from collections.abc import AsyncIterator
from typing import Optional

import anyio
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agent.genie import is_answering, open_conversation, respond
from app.agent.llm import LLM, get_llm
from app.auth import (
    NO_USER_HASH,
    UNUSABLE_HASH,
    create_token,
    decode_token,
    get_current_user,
    hash_password,
    new_user_id,
    verify_password,
)
from app.config import get_settings
from app.db import SessionLocal, get_db
from app.domain import (
    add_cart_item,
    cancel_user_order,
    cart_snapshot,
    json_list,
    menu_for_user,
    order_cards,
    place_confirmed_order,
    preview_cart_order,
    search_restaurant_cards,
    set_default_location,
    usual_orders,
)
from app.mcp.oauth import decide_request, describe_request, disconnect, list_connections
from app.models import ChatTurn, Confirmation, Conversation, Order, Profile, User
from app.payments import complete_payment, payments_enabled, recover_payments, start_payment
from app.rate_limit import (
    chat_daily_limiter,
    chat_limiter,
    client_ip,
    eval_token_limiter,
    login_account_limiter,
    login_limiter,
    signup_limiter,
)
from app.schemas import (
    AddCartInput,
    ChatInput,
    ConnectDecision,
    ConnectRequest,
    LoginInput,
    PlaceOrderInput,
    PreviewOrderInput,
    ProfileInput,
    ProfileUpdate,
    SignupInput,
    VerifyPaymentInput,
)

router = APIRouter()

ORDER_CHECK_SECONDS = 1.5
ORDER_STREAM_SECONDS = 900  # As long as an access token lasts; the browser then connects again.
MAX_ORDER_STREAMS = 6
_order_streams: Counter[str] = Counter()


def _profile_out(profile: Profile) -> dict:
    return {
        "name": profile.name,
        "city": profile.city,
        "address_line": profile.address_line,
        "diet": profile.diet,
        "allergens": json_list(profile.allergens_json),
        "budget": profile.budget,
        "lat": profile.lat,
        "lng": profile.lng,
    }


def _create_user(
    db: Session, email: str, password_hash: str, data: ProfileInput, is_eval: bool = False, name: str = ""
) -> User:
    user = User(id=new_user_id(), email=email, password_hash=password_hash, is_eval=is_eval)
    profile = Profile(
        user_id=user.id,
        name=name,
        city=data.city.strip(),
        address_line=data.address_line,
        diet=data.diet,
        allergens_json=json.dumps(data.allergens),
        budget=data.budget,
        lat=data.lat,
        lng=data.lng,
    )
    if profile.lat is None or profile.lng is None:
        set_default_location(db, profile)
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


def _signed_in(response: Response, user: User) -> dict:
    _set_refresh_cookie(response, user)
    return {"token": create_token(user, "web"), "profile": _profile_out(user.profile)}


@router.post("/auth/signup", status_code=201)
def signup(payload: SignupInput, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    signup_limiter.hit(client_ip(request))
    user = _create_user(db, payload.email.lower(), hash_password(payload.password), payload, name=payload.name)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, detail="Email already registered") from exc
    return _signed_in(response, user)


@router.post("/auth/login")
def login(payload: LoginInput, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    email = payload.email.lower().strip()
    attempt_key = "{}|{}".format(client_ip(request), email)
    login_limiter.hit(attempt_key)
    login_account_limiter.hit(email)
    user = db.scalar(select(User).where(User.email == email))
    correct = verify_password(payload.password, user.password_hash if user else NO_USER_HASH)
    if not user or not correct:
        raise HTTPException(401, detail="Invalid email or password")
    login_limiter.reset(attempt_key)
    return _signed_in(response, user)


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
    moved = any(key in patch and patch[key] != getattr(user.profile, key) for key in ("city", "address_line"))
    for key, value in patch.items():
        if key == "allergens":
            key = "allergens_json"
            value = json.dumps(value)
        setattr(user.profile, key, value)
    if moved and not {"lat", "lng"} <= patch.keys():
        # The old coordinates belong to the old address.
        set_default_location(db, user.profile)
    db.query(Confirmation).filter(Confirmation.user_id == user.id, Confirmation.used_at.is_(None)).delete()
    db.commit()
    db.refresh(user.profile)
    return _profile_out(user.profile)


@router.post("/api/mcp/token")
def mcp_token(user: User = Depends(get_current_user)) -> dict:
    """A key that lets an assistant such as Claude act as this user. Signing out revokes it."""
    return {"token": create_token(user, "mcp"), "expires_in": get_settings().jwt_ttl_seconds}


@router.post("/api/connections/request")
def connection_request(
    payload: ConnectRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> dict:
    """What an assistant is asking for, shown before the user decides."""
    return describe_request(db, payload.request)


@router.post("/api/connections/decision")
def connection_decision(
    payload: ConnectDecision, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> dict:
    return {"redirect_to": decide_request(db, user, payload.request, payload.allow)}


@router.get("/api/connections")
def connections(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[dict]:
    return list_connections(db, user)


@router.delete("/api/connections/{connection_id}", status_code=204)
def delete_connection(
    connection_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> Response:
    disconnect(db, user, connection_id)
    return Response(status_code=204)


@router.post("/api/eval/token")
def eval_token(payload: ProfileInput, request: Request, db: Session = Depends(get_db)) -> dict:
    eval_token_limiter.hit(client_ip(request))
    # Unique synthetic identity ensures each call returns an independent test user.
    user = _create_user(
        db,
        "eval-{}@twiggy.invalid".format(secrets.token_hex(12)),
        UNUSABLE_HASH,
        payload,
        True,
    )
    db.commit()
    return {"token": create_token(user, "mcp")}


@router.get("/api/restaurants")
def search_restaurants(
    q: Optional[str] = Query(default=None, max_length=120),
    cuisine: Optional[str] = Query(default=None, max_length=80),
    veg: Optional[bool] = None,
    max_price: Optional[int] = Query(default=None, ge=0),
    min_rating: Optional[float] = Query(default=None, ge=0, le=5),
    max_eta: Optional[int] = Query(default=None, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[dict]:
    return search_restaurant_cards(
        db,
        user,
        query=q,
        cuisine=cuisine,
        veg=veg,
        max_price=max_price,
        min_rating=min_rating,
        max_eta=max_eta,
    )


@router.get("/api/restaurants/{restaurant_id}/menu")
def get_menu(restaurant_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return menu_for_user(db, user, restaurant_id)


@router.get("/api/cart")
def view_cart(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    value = cart_snapshot(db, user)
    db.commit()
    return value


@router.post("/api/cart/items")
def add_to_cart(payload: AddCartInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return add_cart_item(
        db, user, payload.dish_id, payload.qty, payload.replace_cart, payload.exclude_allergens, payload.max_total
    )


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
    orders = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(50))
    result = order_cards(db, orders.all())
    db.commit()
    return result


@router.get("/api/usual")
def get_usual(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    """What the user orders most, for suggesting it at the start of a chat."""
    return usual_orders(db, user)


@router.get("/api/orders/{order_id}")
def track_order(order_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if not order:
        raise HTTPException(404, detail="Order not found")
    result = order_cards(db, [order])[0]
    db.commit()
    return result


@router.get("/api/orders/{order_id}/events")
def order_events(
    order_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> StreamingResponse:
    """Push the order as a server-sent event now and at each new step, until it is delivered or cancelled."""
    user_id = user.id
    if not db.scalar(select(Order.id).where(Order.id == order_id, Order.user_id == user_id)):
        raise HTTPException(404, detail="Order not found")
    if _order_streams[user_id] >= MAX_ORDER_STREAMS:
        raise HTTPException(429, detail="This order is already open in several places.")
    db.commit()

    def read() -> dict:
        with SessionLocal.begin() as own_db:
            return order_cards(own_db, [own_db.get_one(Order, order_id)])[0]

    async def events() -> AsyncIterator[str]:
        _order_streams[user_id] += 1
        try:
            shown, sent_at, ends_at = None, 0.0, time.monotonic() + ORDER_STREAM_SECONDS
            while time.monotonic() < ends_at:
                order = await anyio.to_thread.run_sync(read)
                if order["status"] != shown:
                    shown, sent_at = order["status"], time.monotonic()
                    yield "data: {}\n\n".format(json.dumps(order, ensure_ascii=False))
                elif time.monotonic() - sent_at > 20:
                    sent_at = time.monotonic()
                    yield ": still here\n\n"  # Proxies close a connection that stays silent.
                if shown in {"DELIVERED", "CANCELLED"}:
                    return
                await anyio.sleep(ORDER_CHECK_SECONDS)
        finally:
            _order_streams[user_id] -= 1
            if not _order_streams[user_id]:
                del _order_streams[user_id]

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(events(), media_type="text/event-stream", headers=headers)


@router.post("/api/orders/{order_id}/cancel")
def cancel_order(order_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return cancel_user_order(db, user, order_id)


@router.get("/api/payments/config")
def payment_config(user: User = Depends(get_current_user)) -> dict:
    return {"enabled": payments_enabled()}


@router.post("/api/payments", status_code=201)
def pay_for_cart(
    payload: PlaceOrderInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> dict:
    """Start paying for a previewed cart. Returns what Razorpay Checkout needs."""
    return start_payment(db, user, payload.confirmation_id)


# Declared before the route with a payment id, which would otherwise match it.
@router.post("/api/payments/recover")
def recover(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    """Place orders for payments that succeeded after the browser lost touch, and retry failed refunds."""
    return {"order_ids": recover_payments(db, user)}


@router.post("/api/payments/{payment_id}/verify")
def verify_payment(
    payment_id: str,
    payload: VerifyPaymentInput,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    return {"order_id": complete_payment(db, user, payment_id, payload.gateway_payment_id, payload.signature)}


@router.post("/api/chat")
def chat(
    payload: ChatInput,
    user: User = Depends(get_current_user),
    llm: LLM = Depends(get_llm),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Stream Genie's answer as server-sent events, one JSON object per event."""
    chat_limiter.hit(user.id)
    chat_daily_limiter.hit(user.id)
    conversation_id = open_conversation(db, user.id, payload.conversation_id, payload.new_chat)
    if not conversation_id:
        raise HTTPException(404, detail="Chat not found")
    user_id = user.id
    db.commit()

    async def events() -> AsyncIterator[str]:
        async for event in respond(user_id, payload.message, llm, conversation_id):
            yield "data: {}\n\n".format(json.dumps(event, ensure_ascii=False))

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Conversation-Id": conversation_id}
    return StreamingResponse(events(), media_type="text/event-stream", headers=headers)


@router.get("/api/chats")
def list_chats(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[dict]:
    """Saved chats, latest first. One whose first message was never answered has no title and is left out."""
    chats = db.scalars(
        select(Conversation)
        .where(Conversation.user_id == user.id, Conversation.title != "")
        .order_by(Conversation.updated_at.desc())
        .limit(100)
    )
    return [{"id": chat.id, "title": chat.title, "updated_at": chat.updated_at.isoformat() + "Z"} for chat in chats]


def _own_chat(db: Session, user: User, chat_id: str) -> Conversation:
    conversation = db.scalar(select(Conversation).where(Conversation.id == chat_id, Conversation.user_id == user.id))
    if not conversation:
        raise HTTPException(404, detail="Chat not found")
    return conversation


@router.get("/api/chats/{chat_id}")
def get_chat(chat_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    conversation = _own_chat(db, user, chat_id)
    turns = db.scalars(
        select(ChatTurn).where(ChatTurn.conversation_id == chat_id).order_by(ChatTurn.id.desc()).limit(200)
    ).all()
    return {
        "id": conversation.id,
        "title": conversation.title,
        "turns": [
            {"user": turn.user_text, "genie": turn.reply, "at": turn.created_at.isoformat() + "Z"}
            for turn in reversed(turns)
        ],
    }


@router.delete("/api/chats/{chat_id}", status_code=204)
def delete_chat(chat_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> None:
    """Forget a chat, its limits, and any approval it was waiting for. The cart and orders are kept."""
    conversation = _own_chat(db, user, chat_id)
    if is_answering(user.id):
        raise HTTPException(409, detail={"code": "BUSY", "message": "Genie is still answering. Try again in a moment."})
    db.query(ChatTurn).filter(ChatTurn.conversation_id == chat_id).delete()
    db.delete(conversation)
    db.commit()
