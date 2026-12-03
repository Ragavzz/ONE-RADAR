"""Authentication and authorization primitives.

Sessions are opaque tokens stored hashed in app_sessions; the token travels
in an HttpOnly cookie. Per-collection role gates live in the model registry
(see models/); this module enforces them and raises the contract error
messages the frontend already knows ("Finance role required", "Admin role
required").
"""

import hashlib
import secrets
import time
from typing import Any

from fastapi import HTTPException, Request, Response

import config
from core import db
from models import REGISTRY


def password_hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), salt.encode(), config.PASSWORD_ITERATIONS
    ).hex()


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    """Strip private credential fields before a user record leaves the API."""
    return {key: value for key, value in user.items() if key not in {"hash", "salt"}}


def create_session(response: Response, user: dict[str, Any], request: Request) -> None:
    token = secrets.token_urlsafe(32)
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO app_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + interval '7 days')",
            (token_digest(token), user["id"]),
        )
        conn.execute(
            "UPDATE app_records SET data = jsonb_set(data, '{lastSignIn}', to_jsonb(%s::text)), updated_at = now() WHERE collection = 'users' AND id = %s",
            (now_iso, user["id"]),
        )
    forwarded_proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    response.set_cookie(
        config.SESSION_COOKIE, token,
        httponly=True, secure=forwarded_proto == "https", samesite="strict",
        max_age=config.SESSION_DAYS * 86400, path="/",
    )


def drop_session(request: Request) -> None:
    token = request.cookies.get(config.SESSION_COOKIE, "")
    if token:
        with db.connect() as conn:
            conn.execute(
                "DELETE FROM app_sessions WHERE token_hash = %s", (token_digest(token),)
            )


def user_from_request(request: Request, *, required: bool = True) -> dict[str, Any] | None:
    """Resolve the signed-in user from the session cookie, or raise 401."""
    token = request.cookies.get(config.SESSION_COOKIE, "")
    if not token:
        if required:
            raise HTTPException(status_code=401, detail="Sign in required")
        return None
    with db.connect() as conn:
        row = conn.execute(
            """SELECT r.data FROM app_sessions s JOIN app_records r
                 ON r.collection = 'users' AND r.id = s.user_id
               WHERE s.token_hash = %s AND s.expires_at > now()""",
            (token_digest(token),),
        ).fetchone()
    user = row["data"] if row else None
    if not user or user.get("active") is False:
        if required:
            raise HTTPException(status_code=401, detail="Session expired; sign in again")
        return None
    return user


def require_collection_access(user: dict[str, Any], collection: str, *, write: bool = False) -> None:
    """Enforce the collection's role gate from the model registry.

    Collections without a registered policy (dynamic stores) stay open to
    every signed-in user, matching the original API behaviour.
    """
    policy = REGISTRY.get(collection)
    if policy is None:
        return
    roles = policy.write_roles if write else policy.read_roles
    if roles is not None and user.get("role") not in roles:
        raise HTTPException(status_code=403, detail=f"{policy.gate_name} role required")
