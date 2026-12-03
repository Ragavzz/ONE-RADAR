"""Per-IP sliding-window rate limiter.

In-process only — good for a single-tenant box behind a trusted proxy. For
multi-tenant or horizontally scaled deployments, move the counters to Redis
and keep this module's API identical.

The window is a deque of timestamps per (IP, bucket). A request is allowed if
the deque is under the per-minute cap; otherwise 429. A short burst allowance
lets a legitimate user type a few rapid queries without tripping the sustained
cap, which is what a scraper or a retry storm looks like.

Disabled entirely when RATE_LIMIT_ENABLED is false (e.g. local dev behind a
VPN with no other tenants).
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException, Request

import config

_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
_LOCK = Lock()
_WINDOW_SECONDS = 60.0


def _client_ip(request: Request) -> str:
    """Best-effort client IP, honouring the X-Forwarded-For set by the proxy."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.client.host if request.client else ""


def _bucket_for(request: Request) -> str:
    ip = _client_ip(request)
    path = request.url.path
    if path.startswith("/auth"):
        kind = "auth"
    elif request.method.upper() == "GET":
        kind = "read"
    else:
        kind = "write"
    return f"{kind}:{ip}"


def _cap(bucket: str) -> int:
    if bucket.startswith("auth:"):
        return config.RATE_LIMIT_AUTH_PER_MIN
    if bucket.startswith("write:"):
        return config.RATE_LIMIT_WRITES_PER_MIN
    return config.RATE_LIMIT_READS_PER_MIN


def check(request: Request) -> None:
    """Raise HTTP 429 if the caller has exceeded their window."""
    if not config.RATE_LIMIT_ENABLED or request.url.path == "/health":
        return
    ip = _client_ip(request)
    if ip in {"127.0.0.1", "::1", "localhost"} or ip.startswith("172."):
        return
    now = time.monotonic()
    bucket = _bucket_for(request)
    cap = _cap(bucket)
    with _LOCK:
        q = _BUCKETS[bucket]
        # Drop timestamps outside the window.
        while q and now - q[0] > _WINDOW_SECONDS:
            q.popleft()
        # Burst allowance: a few requests above the sustained cap are fine.
        if len(q) >= cap + config.RATE_LIMIT_BURST:
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Wait a moment and try again.",
                headers={"Retry-After": "60"},
            )
        q.append(now)