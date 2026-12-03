"""Liveness probe used by compose healthchecks."""

from fastapi import APIRouter

from core import db

router = APIRouter()


@router.get("/health")
def health() -> dict[str, bool]:
    with db.connect() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}
