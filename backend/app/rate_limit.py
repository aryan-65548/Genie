import threading
import time
from collections import deque

from fastapi import HTTPException, Request

from app.config import get_settings


class RateLimiter:
    """In-memory sliding window. Limits are per process, which suits a single-instance deployment."""

    def __init__(self, limit: int, window_seconds: int, message: str) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self.message = message
        self._requests: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> None:
        """Count one request, or raise 429 if the key is already at its limit."""
        now = time.monotonic()
        with self._lock:
            if len(self._requests) > 1000:
                self._requests = {
                    name: times for name, times in self._requests.items() if now - times[-1] < self.window_seconds
                }
            times = self._requests.setdefault(key, deque())
            while times and now - times[0] >= self.window_seconds:
                times.popleft()
            if len(times) >= self.limit:
                raise HTTPException(
                    429,
                    detail={"code": "RATE_LIMITED", "message": self.message},
                    headers={"Retry-After": str(self.window_seconds)},
                )
            times.append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._requests.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._requests.clear()


def client_ip(request: Request) -> str:
    """Use the proxy's client-IP header only when the deployment names one; otherwise it could be forged."""
    header = get_settings().client_ip_header
    forwarded = request.headers.get(header, "").strip() if header else ""
    return forwarded or (request.client.host if request.client else "unknown")


eval_token_limiter = RateLimiter(120, 60, "Too many eval tokens requested from this IP. Try again shortly.")
login_limiter = RateLimiter(10, 300, "Too many login attempts. Try again in a few minutes.")
signup_limiter = RateLimiter(10, 900, "Too many signups from this network. Try again in a few minutes.")
chat_limiter = RateLimiter(10, 60, "You're sending messages too quickly. Try again in a minute.")
chat_daily_limiter = RateLimiter(100, 86400, "You've reached today's chat limit. Try again tomorrow.")
register_limiter = RateLimiter(60, 600, "Too many apps are connecting from this network. Try again shortly.")
# A higher ceiling per account slows guessing that is spread over many addresses.
login_account_limiter = RateLimiter(50, 300, "Too many login attempts. Try again in a few minutes.")
