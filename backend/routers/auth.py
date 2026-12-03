"""Authentication endpoints: admin setup, signup, login, logout, session.

Logic is unchanged from the pre-split main.py; only imports moved.
"""

import hashlib
import re
import secrets
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb

import config
from core import db, security

router = APIRouter(prefix="/api/auth")

_LOGIN_FAILURES: dict[str, list[float]] = {}


def _check_login_lockout(email: str) -> None:
    now = time.time()
    attempts = [t for t in _LOGIN_FAILURES.get(email, []) if now - t < 300]
    _LOGIN_FAILURES[email] = attempts
    if len(attempts) >= 5:
        remaining_secs = int(300 - (now - attempts[0]))
        remaining_mins = max(1, (remaining_secs + 59) // 60)
        raise HTTPException(
            status_code=429,
            detail=f"Too many wrong attempts. Sign-in is locked for {remaining_mins} minute(s)."
        )


def _record_login_failure(email: str) -> None:
    now = time.time()
    attempts = [t for t in _LOGIN_FAILURES.get(email, []) if now - t < 300]
    attempts.append(now)
    _LOGIN_FAILURES[email] = attempts


def _clear_login_failures(email: str) -> None:
    _LOGIN_FAILURES.pop(email, None)


EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class AuthInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=256)


class SetupInput(AuthInput):
    name: str = Field(min_length=1, max_length=120)


class SignupInput(SetupInput):
    pass


class EmailInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _new_user(email: str, name: str, password: str, role: str, active: bool) -> dict[str, Any]:
    salt = secrets.token_hex(16)
    return {
        "id": "u-" + re.sub(r"[^a-z0-9]+", "-", email).strip("-"),
        "email": email,
        "name": name,
        "role": role,
        "active": active,
        "salt": salt,
        "hash": security.password_hash(password, salt),
        "passwordScheme": "pbkdf2-sha256",
        "createdAt": _now_iso(),
    }


@router.get("/status")
def auth_status() -> dict[str, bool]:
    with db.connect() as conn:
        row = conn.execute("SELECT 1 FROM app_records WHERE collection = 'users' LIMIT 1").fetchone()
    return {"setup_required": row is None}


@router.post("/setup")
def setup_admin(body: SetupInput, request: Request, response: Response) -> dict[str, Any]:
    email = body.email.strip().lower()
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(status_code=422, detail="Enter a valid email")
    user = _new_user(email, body.name.strip(), body.password, role="Admin", active=True)
    with db.connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(41720861)")
        exists = conn.execute("SELECT 1 FROM app_records WHERE collection = 'users' LIMIT 1").fetchone()
        if exists:
            raise HTTPException(status_code=409, detail="Admin setup has already been completed")
        conn.execute(
            "INSERT INTO app_records (collection, id, data) VALUES ('users', %s, %s)",
            (user["id"], Jsonb(user)),
        )
    security.create_session(response, user, request)
    return security.public_user(user)


@router.post("/signup")
def signup(body: SignupInput) -> dict[str, str]:
    email = body.email.strip().lower()
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(status_code=422, detail="Enter a valid email")
    if not body.name.strip():
        raise HTTPException(status_code=422, detail="Enter your name")
    user = _new_user(email, body.name.strip(), body.password, role="Viewer", active=False)
    user["approvalStatus"] = "pending"
    with db.connect() as conn:
        exists = conn.execute(
            "SELECT 1 FROM app_records WHERE collection = 'users' AND id = %s", (user["id"],)
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO app_records (collection, id, data) VALUES ('users', %s, %s) ON CONFLICT DO NOTHING",
                (user["id"], Jsonb(user)),
            )
    # Never reveal whether an account exists; an Admin can review new requests in Team.
    return {"message": "If this address can be registered, an administrator will review the access request."}


@router.post("/forgot-password")
def forgot_password(body: EmailInput) -> dict[str, str]:
    email = body.email.strip().lower()
    if EMAIL_RE.fullmatch(email):
        reset_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with db.connect() as conn:
            conn.execute(
                "UPDATE app_records SET data = jsonb_set(data, '{resetRequestedAt}', to_jsonb(%s::text)), updated_at = now() WHERE collection = 'users' AND lower(data->>'email') = %s AND data->>'active' = 'true'",
                (reset_at, email),
            )
    return {"message": "If the account exists, an administrator can review the password reset request."}


@router.post("/login")
def login(body: AuthInput, request: Request, response: Response) -> dict[str, Any]:
    email = body.email.strip().lower()
    _check_login_lockout(email)
    with db.connect() as conn:
        row = conn.execute(
            "SELECT data FROM app_records WHERE collection = 'users' AND lower(data->>'email') = %s LIMIT 1",
            (email,),
        ).fetchone()
    user = row["data"] if row else None
    needs_upgrade = False
    if user and user.get("passwordScheme") == "pbkdf2-sha256":
        candidate = security.password_hash(body.password, str(user.get("salt", "")))
        if not secrets.compare_digest(str(user.get("hash", "")), candidate):
            # NFR-01: Support legacy 310,000 iteration hashes and upgrade at sign-in
            legacy_candidate = hashlib.pbkdf2_hmac(
                "sha256", body.password.encode(), str(user.get("salt", "")).encode(), 310_000
            ).hex()
            if secrets.compare_digest(str(user.get("hash", "")), legacy_candidate):
                candidate = str(user.get("hash", ""))
                needs_upgrade = True
    elif user and str(user.get("hash", "")).startswith("p2$"):
        candidate = "p2$" + hashlib.pbkdf2_hmac(
            "sha256", body.password.encode(), str(user.get("salt", "")).encode(), 210_000
        ).hex()
        needs_upgrade = True
    else:
        candidate = hashlib.sha256(f"{user.get('salt', '')}|{body.password}".encode()).hexdigest() if user else ""
        if user and secrets.compare_digest(str(user.get("hash", "")), candidate):
            needs_upgrade = True
    if not user or user.get("active") is False or not secrets.compare_digest(str(user.get("hash", "")), candidate):
        _record_login_failure(email)
        raise HTTPException(status_code=401, detail="Email or password is not correct")
    _clear_login_failures(email)
    user["lastSignIn"] = _now_iso()
    with db.connect() as conn:
        if needs_upgrade or user.get("passwordScheme") != "pbkdf2-sha256":
            # upgrade legacy logins to current pbkdf2 scheme (210,000 iterations)
            user["salt"] = secrets.token_hex(16)
            user["hash"] = security.password_hash(body.password, user["salt"])
            user["passwordScheme"] = "pbkdf2-sha256"
            conn.execute(
                "UPDATE app_records SET data = %s, updated_at = now() WHERE collection = 'users' AND id = %s",
                (Jsonb(user), user["id"]),
            )
        else:
            conn.execute(
                "UPDATE app_records SET data = jsonb_set(data, '{lastSignIn}', to_jsonb(%s::text)), updated_at = now() WHERE collection = 'users' AND id = %s",
                (_now_iso(), user["id"]),
            )
    security.create_session(response, user, request)
    return security.public_user(user)


@router.get("/me")
def auth_me(request: Request) -> dict[str, Any]:
    user = security.user_from_request(request)
    return security.public_user(user)


@router.post("/logout")
def logout(request: Request, response: Response) -> dict[str, bool]:
    security.drop_session(request)
    response.delete_cookie(config.SESSION_COOKIE, path="/", httponly=True, samesite="strict")
    return {"ok": True}
