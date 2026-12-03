"""Audit trail middleware.

Every mutating (non-GET) request is recorded in ``app_audit_log`` so a breach
or a mistake is traceable to a user and a moment. Routers never write here —
this middleware owns the table.

The row is written *after* the response, so the recorded status code reflects
what actually happened. A failed DB write must never break the request: the
worst case is a silent gap in the audit trail, never a 500 for the caller.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from core import db

log = logging.getLogger("one-radar.audit")

# Endpoints whose payload we never want persisted in the audit detail column
# (auth failures can carry password attempts; chat carries user prompts).
_REDACT_PATHS = ("/auth/login", "/auth/register", "/auth/reset", "/chat")


def _redact(path: str, detail: str) -> str:
    if any(path.startswith(p) for p in _REDACT_PATHS):
        return "[redacted]"
    return detail


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.client.host if request.client else ""


class AuditMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        if request.method.upper() == "GET":
            return response

        path = request.url.path
        user: dict[str, Any] | None = None
        try:
            from core import security
            user = security.user_from_request(request, required=False)
        except Exception:
            user = None

        detail = _redact(path, "")
        try:
            with db.connect() as conn:
                conn.execute(
                    """INSERT INTO app_audit_log
                       (user_id, user_role, method, path, status_code, ip, user_agent, detail)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    (
                        user.get("id") if user else None,
                        user.get("role") if user else None,
                        request.method,
                        path,
                        response.status_code,
                        _client_ip(request),
                        request.headers.get("user-agent", ""),
                        detail,
                    ),
                )
        except Exception as exc:  # noqa: BLE001 — audit must never break a request
            log.warning("audit write failed for %s %s: %s", request.method, path, exc)
        return response