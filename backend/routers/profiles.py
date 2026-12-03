"""Resolve user ids to display names/roles for activity logs."""

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from core import db, security

router = APIRouter(prefix="/api/users")


class ProfilesInput(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=200)


@router.post("/profiles")
def user_profiles(body: ProfilesInput, request: Request) -> dict[str, dict[str, str]]:
    """Batch user lookup; never exposes credential or email fields."""
    security.user_from_request(request)
    ids = list(dict.fromkeys(body.ids))[:200]
    if not ids:
        return {}
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, data FROM app_records WHERE collection = 'users' AND id = ANY(%s)",
            (ids,),
        ).fetchall()
    return {
        row["id"]: {
            "id": row["id"],
            "name": str(row["data"].get("name") or "Team member"),
            "role": str(row["data"].get("role") or "Sales"),
        }
        for row in rows
    }
