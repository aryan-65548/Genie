"""Pay for a cart online with Razorpay, in test mode.

The confirmed cart is copied before the payment starts, and the order is created from that copy once Razorpay
itself says the money was captured. Nothing the browser sends decides the amount or whether it was paid.
"""

import hashlib
import hmac
import json
import logging
from datetime import datetime, timedelta
from typing import Any

import httpx
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth import new_user_id
from app.config import get_settings
from app.domain import claim_confirmation, create_order, empty_cart, lock_cart, order_snapshot
from app.models import Payment, User

logger = logging.getLogger(__name__)
RAZORPAY_URL = "https://api.razorpay.com/v1"
TIMEOUT_SECONDS = 15
RECOVER_HOURS = 24


class GatewayError(Exception):
    """Razorpay could not be reached, or refused the request."""


def payments_enabled() -> bool:
    """Only test keys count: no food is really delivered, so real money must never be taken."""
    settings = get_settings()
    return settings.razorpay_key_id.startswith("rzp_test_") and bool(settings.razorpay_key_secret)


def _gateway(method: str, path: str, body: dict | None = None, headers: dict | None = None) -> dict[str, Any]:
    settings = get_settings()
    try:
        response = httpx.request(
            method,
            RAZORPAY_URL + path,
            json=body,
            headers=headers,
            auth=(settings.razorpay_key_id, settings.razorpay_key_secret),
            timeout=TIMEOUT_SECONDS,
        )
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise GatewayError(type(exc).__name__) from exc
    if not response.is_success:
        error = data.get("error") if isinstance(data, dict) else None
        raise GatewayError("HTTP {} {}".format(response.status_code, (error or {}).get("description", ""))[:300])
    return data


def _unavailable(exc: GatewayError) -> HTTPException:
    logger.error("Razorpay request failed: %s", exc)
    message = "The payment service isn't responding. You can try again or pay on delivery."
    return HTTPException(502, detail={"code": "PAYMENT_UNAVAILABLE", "message": message})


def start_payment(db: Session, user: User, confirmation_id: str) -> dict[str, Any]:
    """Turn a confirmed cart into a Razorpay order for exactly that amount."""
    if not payments_enabled():
        message = "Online payment isn't set up. You can pay on delivery."
        raise HTTPException(503, detail={"code": "PAYMENTS_NOT_CONFIGURED", "message": message})
    # A payment that went through while the browser was closed must not be asked for twice.
    recovered = recover_payments(db, user)
    if recovered:
        return {"order_id": recovered[0]}
    cart, restaurant, pairs, total = claim_confirmation(db, user, confirmation_id)
    snapshot = {**order_snapshot(user, restaurant, pairs, total), "cart_version": cart.version}
    payment_id = new_user_id()
    db.commit()  # Release the cart before waiting for Razorpay.
    try:
        gateway_order = _gateway(
            "POST", "/orders", {"amount": total * 100, "currency": "INR", "receipt": payment_id, "payment_capture": 1}
        )
    except GatewayError as exc:
        raise _unavailable(exc) from exc
    db.add(
        Payment(
            id=payment_id,
            user_id=user.id,
            gateway_order_id=gateway_order["id"],
            amount=total,
            status="CREATED",
            snapshot_json=json.dumps(snapshot),
        )
    )
    db.commit()
    return {
        "payment_id": payment_id,
        "key_id": get_settings().razorpay_key_id,
        "gateway_order_id": gateway_order["id"],
        "amount": total * 100,
        "currency": "INR",
    }


def complete_payment(db: Session, user: User, payment_id: str, gateway_payment_id: str, signature: str) -> str:
    """Check what the browser reported, then place the order. Returns the order id."""
    payment = db.scalar(select(Payment).where(Payment.id == payment_id, Payment.user_id == user.id))
    if not payment:
        raise HTTPException(404, detail="Payment not found")
    signed = "{}|{}".format(payment.gateway_order_id, gateway_payment_id).encode()
    expected = hmac.new(get_settings().razorpay_key_secret.encode(), signed, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), signature.encode()):
        message = "We couldn't verify this payment, so nothing was ordered."
        raise HTTPException(400, detail={"code": "PAYMENT_NOT_VERIFIED", "message": message})
    if payment.order_id:
        return payment.order_id
    db.commit()  # Give the connection back before waiting for Razorpay.
    try:
        paid = _settle(payment, _gateway("GET", "/payments/" + gateway_payment_id))
    except GatewayError as exc:
        raise _unavailable(exc) from exc
    if not paid:
        message = "Your payment is still being processed. Check My orders in a minute."
        raise HTTPException(409, detail={"code": "PAYMENT_PENDING", "message": message})
    return _place_paid_order(db, user, payment, gateway_payment_id)


def _settle(payment: Payment, details: dict[str, Any]) -> bool:
    """Whether this is a full payment for this order that Razorpay has captured, capturing it if needed."""
    expected = (payment.gateway_order_id, payment.amount * 100, "INR")
    if (details.get("order_id"), details.get("amount"), details.get("currency")) != expected:
        return False
    if details.get("status") == "authorized":
        body = {"amount": payment.amount * 100, "currency": "INR"}
        details = _gateway("POST", "/payments/{}/capture".format(details["id"]), body)
    return details.get("status") == "captured"


def _place_paid_order(db: Session, user: User, payment: Payment, gateway_payment_id: str) -> str:
    """Create the order once, however many times the same payment is reported."""
    cart = lock_cart(db, user.id)
    claimed = db.execute(
        update(Payment)
        .where(Payment.id == payment.id, Payment.status == "CREATED")
        .values(status="PAID", gateway_payment_id=gateway_payment_id)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount == 1:
        snapshot = json.loads(payment.snapshot_json)
        order = create_order(db, user, snapshot)
        db.execute(
            update(Payment)
            .where(Payment.id == payment.id)
            .values(order_id=order.id)
            .execution_options(synchronize_session=False)
        )
        if cart.version == snapshot["cart_version"]:
            empty_cart(db, cart)
    db.commit()
    db.refresh(payment)
    return payment.order_id


def recover_payments(db: Session, user: User) -> list[str]:
    """Finish payments whose result never reached us, and refunds that failed. Returns new order ids."""
    if not payments_enabled():
        return []
    since = datetime.utcnow() - timedelta(hours=RECOVER_HOURS)
    waiting = db.scalars(
        select(Payment)
        .where(Payment.user_id == user.id, Payment.status == "CREATED", Payment.created_at > since)
        .order_by(Payment.created_at.desc())
        .limit(5)
    ).all()
    refunds = db.scalars(select(Payment).where(Payment.user_id == user.id, Payment.status == "REFUND_DUE")).all()
    db.commit()  # Give the connection back before waiting for Razorpay.
    placed = []
    for payment in waiting:
        try:
            attempts = _gateway("GET", "/orders/{}/payments".format(payment.gateway_order_id)).get("items", [])
            paid = next((attempt for attempt in attempts if _settle(payment, attempt)), None)
        except GatewayError as exc:
            logger.warning("Could not check a payment: %s", exc)
            continue
        if paid:
            placed.append(_place_paid_order(db, user, payment, paid["id"]))
    for payment in refunds:
        send_refund(db, payment)
    return placed


def send_refund(db: Session, payment: Payment) -> None:
    """Return the full amount. If this fails the payment stays REFUND_DUE and is tried again later."""
    try:
        _gateway(
            "POST",
            "/payments/{}/refund".format(payment.gateway_payment_id),
            {"amount": payment.amount * 100},
            # Razorpay refunds once per key, so a retry after a timeout can't pay twice.
            {"X-Refund-Idempotency": payment.id},
        )
    except GatewayError as exc:
        if "fully refunded" not in str(exc):
            logger.error("Refund for payment %s failed, will retry: %s", payment.id, exc)
            return
    payment.status = "REFUNDED"
    db.commit()
