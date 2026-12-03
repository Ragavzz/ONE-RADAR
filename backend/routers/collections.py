"""Generic document CRUD for every model collection.

Route shapes and response bodies are the app's API contract — the React
workspace store polls exactly these paths and shapes:

  GET    /api/collections                    -> ["orders", ...]
  GET    /api/collections/{collection}       -> [{id, data}, ...]
  POST   /api/collections/{collection}       -> {id, data}
  GET    /api/collections/{collection}/{id}  -> {id, exists, data}
  PUT    /api/collections/{collection}/{id}  -> {id, data}  (upsert)
  PATCH  /api/collections/{collection}/{id}  -> {id, data}  (merge)
  DELETE /api/collections/{collection}/{id}  -> {ok: true}
  DELETE /api/collections/{collection}       -> {deleted: n}

Role gates come from the model registry; the users collection additionally
masks credentials and self-filters non-admin reads here.
"""

import re
from typing import Any

from fastapi import Body, HTTPException, Request

from core import db, security
from models import REGISTRY

from fastapi import APIRouter
from psycopg.types.json import Jsonb

router = APIRouter()


def validate_collection(collection: str) -> None:
    """Collections are dynamic (the store is generic); only the name is checked."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", collection):
        raise HTTPException(status_code=400, detail="Invalid collection name")


def validate_record(data: Any, collection: str = "") -> dict[str, Any]:
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="A record must be a JSON object")
    cleaned = dict(data)
    # NFR06 Data protection: No API keys or passwords stored in records
    if collection != "users":
        for k in ("password", "password_hash", "plainPassword", "api_key", "apiKey", "secret_key", "secretKey"):
            cleaned.pop(k, None)
    # NFR06 Data protection: only last 4 Aadhaar digits; never store full Aadhaar numbers
    for aadhar_key in ("aadhaar", "aadhaarNo", "aadhaarNumber", "aadhar", "aadharNo"):
        if aadhar_key in cleaned:
            val = str(cleaned.pop(aadhar_key) or "").strip().replace(" ", "").replace("-", "")
            if val:
                cleaned["aadhaar4"] = val[-4:]
    if "aadhaar4" in cleaned:
        cleaned["aadhaar4"] = str(cleaned["aadhaar4"]).strip()[-4:]
    return cleaned


def _mask(row: dict[str, Any]) -> dict[str, Any]:
    return {**row, "data": security.public_user(row["data"])}


def _mask_employee(data: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    """Isolate sensitive compensation, banking, and government ID data for non-HR/Admin users."""
    role = user.get("role", "")
    is_hr_or_admin = role in {"Admin", "HR"}
    user_email = (user.get("email") or "").strip().lower()
    emp_email = (data.get("email") or "").strip().lower()
    is_self = bool(user_email and emp_email and user_email == emp_email)

    # HR and Admin have full access
    if is_hr_or_admin:
        return data

    masked = dict(data)
    # Mask Aadhaar and PAN for non-privileged viewers
    if "aadhaar4" in masked and not is_self:
        masked["aadhaar4"] = "••••"
    if "pan" in masked and masked["pan"] and not is_self:
        p = str(masked["pan"])
        masked["pan"] = p[:2] + "•••••" + p[-1:] if len(p) >= 10 else "••••••••••"

    # Restrict salary and banking details from colleagues
    if not is_self:
        masked.pop("ctcAnnual", None)
        masked.pop("bonusAnnual", None)
        masked.pop("d80C", None)
        masked.pop("d80D", None)
        masked.pop("dHRA", None)
        masked.pop("acct", None)
        masked.pop("ifsc", None)
        masked.pop("bankName", None)
        masked.pop("uan", None)
        masked.pop("esicNo", None)
        masked.pop("revisions", None)
        masked.pop("docs", None)
    return masked


@router.get("/api/collections")
def list_collections(request: Request) -> list[str]:
    user = security.user_from_request(request)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT collection FROM app_records ORDER BY collection"
        ).fetchall()
    return [
        row["collection"]
        for row in rows
        if row["collection"] != "users" or user.get("role") == "Admin"
    ]


@router.get("/api/collections/{collection}")
def list_records(collection: str, request: Request) -> list[dict[str, Any]]:
    validate_collection(collection)
    user = security.user_from_request(request)
    security.require_collection_access(user, collection)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, data FROM app_records WHERE collection = %s ORDER BY id",
            (collection,),
        ).fetchall()
    if collection == "users":
        rows = [row for row in rows if user.get("role") == "Admin" or row["id"] == user["id"]]
        rows = [_mask(row) for row in rows]
    elif collection == "employees":
        rows = [_mask_employee(row, user) for row in rows]
    return rows


@router.post("/api/collections/{collection}", status_code=201)
def create_record(collection: str, request: Request, record: Any = Body(...)) -> dict[str, Any]:
    validate_collection(collection)
    user = security.user_from_request(request)
    security.require_collection_access(user, collection, write=True)
    data = validate_record(record, collection)
    record_id = data.get("id")
    if not record_id:
        raise HTTPException(status_code=400, detail="Record must include an id")
    with db.connect() as conn:
        row = conn.execute(
            """INSERT INTO app_records (collection, id, data) VALUES (%s, %s, %s)
               ON CONFLICT (collection, id) DO UPDATE
               SET data = EXCLUDED.data, updated_at = now() RETURNING id, data""",
            (collection, str(record_id), Jsonb(data)),
        ).fetchone()

    # Trigger allocation notification if newly assigned
    if collection in {"work", "tasks"} and data.get("status") != "Done":
        try:
            from core import mailer
            assignee = data.get("assignee") if collection == "work" else data.get("owner")
            if assignee:
                mailer.send_task_allocated_email(
                    task=data,
                    assignee_ident=assignee,
                    assigner_name=user.get("name") or "Management",
                    collection=collection,
                )
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("one-radar").warning("Task allocation email failed: %s", exc)

    # Trigger leave request / decision email
    if collection == "leaves":
        try:
            from core import mailer
            emp_ident = data.get("empId")
            if emp_ident:
                with db.connect() as mail_conn:
                    emp, mgr = mailer.lookup_person_and_manager(mail_conn, emp_ident)
                st = (data.get("status") or "Pending").strip().capitalize()
                if st == "Pending":
                    mailer.send_leave_requested_email(data, emp, mgr)
                elif st in {"Approved", "Rejected", "Cancelled"}:
                    mailer.send_leave_decision_email(
                        data, emp, mgr, decider_name=data.get("decidedBy") or user.get("name") or "HR Management"
                    )
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("one-radar").warning("Leave email failed on POST: %s", exc)

    return _mask(row) if collection == "users" else row


@router.get("/api/collections/{collection}/{record_id:path}")
def get_record(collection: str, record_id: str, request: Request) -> dict[str, Any]:
    validate_collection(collection)
    user = security.user_from_request(request)
    security.require_collection_access(user, collection)
    with db.connect() as conn:
        row = conn.execute(
            "SELECT id, data FROM app_records WHERE collection = %s AND id = %s",
            (collection, record_id),
        ).fetchone()
    if collection == "users" and user.get("role") != "Admin" and record_id != user["id"]:
        raise HTTPException(status_code=403, detail="Admin role required")
    if row and collection == "users":
        row = _mask(row)
    elif row and collection == "employees":
        row = _mask_employee(row, user)
    return {**row, "exists": True} if row else {"id": record_id, "exists": False}


@router.put("/api/collections/{collection}/{record_id:path}")
def put_record(collection: str, record_id: str, request: Request, record: Any = Body(...)) -> dict[str, Any]:
    validate_collection(collection)
    user = security.user_from_request(request)
    # Allow employee self-service to update their own employee record (e.g. docs, profileRequest)
    is_self_emp = False
    if collection == "employees" and user.get("role") not in {"Admin", "HR"}:
        with db.connect() as conn:
            existing_emp = conn.execute(
                "SELECT data FROM app_records WHERE collection = 'employees' AND id = %s", (record_id,)
            ).fetchone()
            if (
                existing_emp
                and (existing_emp["data"].get("email") or "").strip().lower()
                == (user.get("email") or "").strip().lower()
            ):
                is_self_emp = True
    if not is_self_emp:
        security.require_collection_access(user, collection, write=True)
    data = validate_record(record, collection)
    data["id"] = record_id
    with db.connect() as conn:
        existing_prev = None
        if collection in {"users", "work", "tasks", "leaves"}:
            existing_prev = conn.execute(
                "SELECT data FROM app_records WHERE collection = %s AND id = %s", (collection, record_id)
            ).fetchone()

        if collection == "users":
            if existing_prev:
                data.setdefault("salt", existing_prev["data"].get("salt"))
                data.setdefault("hash", existing_prev["data"].get("hash"))
                if data.get("hash") != existing_prev["data"].get("hash"):
                    data.pop("resetRequestedAt", None)
                    conn.execute("DELETE FROM app_sessions WHERE user_id = %s", (record_id,))
            if record_id == user["id"] and (data.get("role") != "Admin" or data.get("active") is False):
                raise HTTPException(status_code=409, detail="You cannot disable or demote your own admin account")

        row = conn.execute(
            """INSERT INTO app_records (collection, id, data) VALUES (%s, %s, %s)
               ON CONFLICT (collection, id) DO UPDATE
               SET data = EXCLUDED.data, updated_at = now() RETURNING id, data""",
            (collection, record_id, Jsonb(data)),
        ).fetchone()

    # Trigger allocation notification if newly assigned or reassigned
    if collection in {"work", "tasks"} and data.get("status") != "Done":
        try:
            prev_data = existing_prev["data"] if existing_prev else {}
            old_assignee = prev_data.get("assignee") if collection == "work" else prev_data.get("owner")
            new_assignee = data.get("assignee") if collection == "work" else data.get("owner")
            # If newly assigned or assigned person changed
            if new_assignee and new_assignee != old_assignee:
                from core import mailer
                mailer.send_task_allocated_email(
                    task=data,
                    assignee_ident=new_assignee,
                    assigner_name=user.get("name") or "Management",
                    collection=collection,
                )
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("one-radar").warning("Task allocation email failed on PUT: %s", exc)

    # Trigger leave request or decision email on PUT
    if collection == "leaves":
        try:
            from core import mailer
            emp_ident = data.get("empId")
            if emp_ident:
                with db.connect() as mail_conn:
                    emp, mgr = mailer.lookup_person_and_manager(mail_conn, emp_ident)
                prev_data = existing_prev["data"] if existing_prev else {}
                prev_status = (prev_data.get("status") or "").strip().capitalize()
                new_status = (data.get("status") or "Pending").strip().capitalize()
                decider = data.get("decidedBy") or user.get("name") or "HR Management"

                if not existing_prev:
                    if new_status == "Pending":
                        mailer.send_leave_requested_email(data, emp, mgr)
                    elif new_status in {"Approved", "Rejected", "Cancelled"}:
                        mailer.send_leave_decision_email(data, emp, mgr, decider_name=decider)
                else:
                    if new_status != prev_status and new_status in {"Approved", "Rejected", "Cancelled"}:
                        mailer.send_leave_decision_email(data, emp, mgr, decider_name=decider)
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("one-radar").warning("Leave email failed on PUT: %s", exc)

    return _mask(row) if collection == "users" else row


@router.patch("/api/collections/{collection}/{record_id:path}")
def patch_record(collection: str, record_id: str, request: Request, record: Any = Body(...)) -> dict[str, Any]:
    validate_collection(collection)
    user = security.user_from_request(request)
    security.require_collection_access(user, collection, write=True)
    data = validate_record(record, collection)
    data["id"] = record_id
    with db.connect() as conn:
        if collection == "users" and record_id == user["id"] and (
            data.get("role", user.get("role")) != "Admin" or data.get("active") is False
        ):
            raise HTTPException(status_code=409, detail="You cannot disable or demote your own admin account")
        row = conn.execute(
            """INSERT INTO app_records (collection, id, data) VALUES (%s, %s, %s)
               ON CONFLICT (collection, id) DO UPDATE
               SET data = app_records.data || EXCLUDED.data, updated_at = now()
               RETURNING id, data""",
            (collection, record_id, Jsonb(data)),
        ).fetchone()
    return _mask(row) if collection == "users" else row


@router.get("/api/audit")
def get_audit_trail(request: Request, limit: int = 150) -> list[dict[str, Any]]:
    user = security.user_from_request(request)
    if user.get("role") not in {"Admin", "Management", "Finance", "Internal Auditor", "Auditor"}:
        raise HTTPException(status_code=403, detail="Audit trail access requires administrative or finance privileges")
    limit = max(1, min(limit, 500))
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT id, user_id, user_role, method, path, status_code, ip, detail, at
               FROM app_audit_log
               ORDER BY at DESC
               LIMIT %s""",
            (limit,),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "who": r["user_id"] or "system",
            "role": r["user_role"] or "",
            "method": r["method"],
            "path": r["path"],
            "statusCode": r["status_code"],
            "ip": r["ip"],
            "detail": r["detail"] or "",
            "at": r["at"].isoformat() if hasattr(r["at"], "isoformat") else str(r["at"]),
        }
        for r in rows
    ]


@router.delete("/api/collections/{collection}/{record_id:path}")
def delete_record(collection: str, record_id: str, request: Request) -> dict[str, bool]:
    validate_collection(collection)
    user = security.user_from_request(request)
    security.require_collection_access(user, collection, write=True)
    if collection == "users" and record_id == user["id"]:
        raise HTTPException(status_code=409, detail="You cannot delete your own account while signed in")
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM app_records WHERE collection = %s AND id = %s",
            (collection, record_id),
        )
    return {"ok": True}


@router.delete("/api/collections/{collection}")
def clear_collection(collection: str, request: Request) -> dict[str, int]:
    validate_collection(collection)
    user = security.user_from_request(request)
    security.require_collection_access(user, collection, write=True)
    with db.connect() as conn:
        result = conn.execute(
            "DELETE FROM app_records WHERE collection = %s", (collection,)
        )
    return {"deleted": result.rowcount}
