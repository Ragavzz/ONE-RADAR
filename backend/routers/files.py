"""Order attachments: upload, stream and delete binary files in PostgreSQL.

The raw file bytes form the request body; the media type and the original
file name travel in the Content-Type and X-File-Name headers.
"""

import re
import secrets
from typing import Any
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Request, Response

import config
from core import db, security

router = APIRouter(prefix="/api/files")


def ascii_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "attachment"
    return cleaned[:120] or "attachment"


@router.post("", status_code=201)
async def upload_file(request: Request) -> dict[str, Any]:
    """Store a PDF or image (up to 20 MB); returns {id, contentType, sizeBytes}."""
    user = security.user_from_request(request)
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type != "application/pdf" and not content_type.startswith("image/"):
        raise HTTPException(status_code=415, detail="Attach a PDF or image file")
    content = await request.body()
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty")
    if len(content) > config.MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="File is over 20 MB")
    filename = unquote(request.headers.get("x-file-name", "")).strip()[:180] or "attachment"
    file_id = "f-" + secrets.token_hex(12)
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO app_files (id, filename, content_type, size_bytes, owner_id, data)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (file_id, filename, content_type, len(content), user["id"], content),
        )
    return {"id": file_id, "contentType": content_type, "sizeBytes": len(content)}


@router.get("/{file_id}")
def download_file(file_id: str, request: Request) -> Response:
    """Stream a stored attachment inline so authorized users can view it."""
    user = security.user_from_request(request)
    with db.connect() as conn:
        row = conn.execute(
            "SELECT filename, content_type, data, owner_id FROM app_files WHERE id = %s", (file_id,)
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="File not found")
    # Access check: Admins and business roles have full access; file owner; employee referencing this document; or referenced in records
    user_role = user.get("role", "")
    allowed = (user_role in {"Admin", "HR", "Sales", "Finance", "Management", "Operations", "Quality", "Employee"}) or (row.get("owner_id") == user["id"])
    if not allowed and user.get("email"):
        u_email = user["email"].strip().lower()
        with db.connect() as conn:
            emp = conn.execute(
                "SELECT 1 FROM app_records WHERE collection = 'employees' AND lower(data->>'email') = %s AND (data->'docs') @> %s::jsonb LIMIT 1",
                (u_email, f'[{{"id": "{file_id}"}}]'),
            ).fetchone()
            if emp:
                allowed = True
    if not allowed:
        with db.connect() as conn:
            rec = conn.execute(
                "SELECT 1 FROM app_records WHERE (data->'files') @> %s::jsonb OR (data->'docs') @> %s::jsonb LIMIT 1",
                (f'[{{"id": "{file_id}"}}]', f'[{{"id": "{file_id}"}}]'),
            ).fetchone()
            if rec:
                allowed = True
    if not allowed:
        raise HTTPException(status_code=403, detail="Access denied to this document")
    return Response(
        content=bytes(row["data"]),
        media_type=row["content_type"],
        headers={
            "Content-Disposition": f'inline; filename="{ascii_filename(row["filename"])}"',
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.delete("/{file_id}")
def delete_file(file_id: str, request: Request) -> dict[str, bool]:
    user = security.user_from_request(request)
    with db.connect() as conn:
        row = conn.execute("SELECT owner_id FROM app_files WHERE id = %s", (file_id,)).fetchone()
        if not row:
            return {"ok": True}
        user_role = user.get("role", "")
        if user_role not in {"Admin", "HR"} and row.get("owner_id") != user["id"]:
            raise HTTPException(status_code=403, detail="Cannot delete document belonging to another user")
        conn.execute("DELETE FROM app_files WHERE id = %s", (file_id,))
    return {"ok": True}
