import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from typing import Any, Optional

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return "pbkdf2_sha256${}${}".format(_b64(salt), _b64(digest))


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, salt_text, expected = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_text + "=" * (-len(salt_text) % 4))
        actual = _b64(hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


# Checked when the email is unknown, so that login takes as long either way and doesn't reveal who has an account.
NO_USER_HASH = "pbkdf2_sha256${}$never-matches".format(_b64(bytes(16)))
# For accounts that must never be able to log in with a password.
UNUSABLE_HASH = "!"


def create_token(user: User, audience: str = "mcp") -> str:
    settings = get_settings()
    ttl = (
        settings.access_token_ttl_seconds
        if audience == "web"
        else settings.refresh_token_ttl_seconds
        if audience == "refresh"
        else settings.jwt_ttl_seconds
    )
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(
        json.dumps(
            {
                "sub": user.id,
                "aud": audience,
                "ver": user.token_version,
                "jti": secrets.token_urlsafe(12),
                "iat": int(time.time()),
                "exp": int(time.time()) + ttl,
            },
            separators=(",", ":"),
        ).encode()
    )
    signing_input = "{}.{}".format(header, payload)
    signature = hmac.new(settings.jwt_secret.encode(), signing_input.encode(), hashlib.sha256).digest()
    return "{}.{}.{}".format(header, payload, _b64(signature))


def decode_token(token: str, audience: Optional[str] = None) -> dict[str, Any]:
    settings = get_settings()
    try:
        header_part, payload_part, signature_part = token.split(".")
        header = json.loads(base64.urlsafe_b64decode(header_part + "=" * (-len(header_part) % 4)))
        if not isinstance(header, dict) or header.get("alg") != "HS256":
            raise ValueError("unsupported algorithm")
        signing_input = "{}.{}".format(header_part, payload_part)
        expected = _b64(hmac.new(settings.jwt_secret.encode(), signing_input.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(expected, signature_part):
            raise ValueError("bad signature")
        payload = json.loads(base64.urlsafe_b64decode(payload_part + "=" * (-len(payload_part) % 4)))
        if int(payload["exp"]) <= int(time.time()):
            raise ValueError("expired")
        if audience and payload.get("aud") != audience:
            raise ValueError("wrong audience")
        return payload
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired bearer token") from exc


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required")
    payload = decode_token(authorization[7:], audience="web")
    user = db.get(User, payload.get("sub"))
    if not user or user.token_version != payload.get("ver"):
        raise HTTPException(status_code=401, detail="Token revoked")
    return user


def new_user_id() -> str:
    return str(uuid.uuid4())
