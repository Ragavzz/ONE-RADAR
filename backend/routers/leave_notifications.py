"""API endpoints for HRMS Leave Email Notifications."""

import logging
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from psycopg.types.json import Jsonb

from core import db, mailer, security

log = logging.getLogger("one-radar.leaves")
router = APIRouter(tags=["leaves"])


@router.post("/api/leaves/notify-request")
def notify_leave_request(request: Request, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Send notification email when a leave application is submitted."""
    user = security.user_from_request(request, required=False) or {}
    emp_ident = payload.get("empId") or payload.get("employeeId") or user.get("id") or ""

    if not emp_ident:
        raise HTTPException(status_code=400, detail="Missing empId in payload")

    with db.connect() as conn:
        emp, mgr = mailer.lookup_person_and_manager(conn, emp_ident)

    sent = mailer.send_leave_requested_email(
        leave=payload,
        employee=emp,
        manager=mgr,
    )
    return {
        "ok": sent,
        "employee": emp.get("name"),
        "employee_email": emp.get("email"),
        "manager": mgr.get("name") if mgr else None,
        "manager_email": mgr.get("email") if mgr else None,
    }


@router.post("/api/leaves/notify-decision")
def notify_leave_decision(request: Request, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Send decision email (Approved, Rejected, Cancelled) to the employee."""
    user = security.user_from_request(request, required=False) or {}
    emp_ident = payload.get("empId") or payload.get("employeeId") or ""

    leave_id = payload.get("id") or payload.get("leaveId") or ""
    with db.connect() as conn:
        if leave_id and not emp_ident:
            row = conn.execute(
                "SELECT data FROM app_records WHERE collection = 'leaves' AND id = %s",
                (leave_id,),
            ).fetchone()
            if row:
                emp_ident = row["data"].get("empId") or ""
                # merge row data with payload overrides
                payload = {**row["data"], **payload}

        emp, mgr = mailer.lookup_person_and_manager(conn, emp_ident)

    decider_name = payload.get("decidedBy") or user.get("name") or "HR Management"
    sent = mailer.send_leave_decision_email(
        leave=payload,
        employee=emp,
        manager=mgr,
        decider_name=decider_name,
    )
    return {
        "ok": sent,
        "status": payload.get("status"),
        "employee": emp.get("name"),
        "employee_email": emp.get("email"),
        "decidedBy": decider_name,
    }


@router.post("/api/leaves/remind-pending")
def remind_pending_leaves(request: Request, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Scan all pending leave requests and send reminder notifications to reporting managers."""
    user = security.user_from_request(request, required=False) or {}
    force = bool(payload.get("force", False))

    reminders_sent = []
    pending_summary = []

    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, data FROM app_records WHERE collection = 'leaves'"
        ).fetchall()

        for r in rows:
            leave = r["data"]
            status = leave.get("status")

            if status == "Pending":
                emp_ident = leave.get("empId") or ""
                emp, mgr = mailer.lookup_person_and_manager(conn, emp_ident)

                info = {
                    "id": r["id"],
                    "empId": emp_ident,
                    "employee": emp.get("name"),
                    "employee_email": emp.get("email"),
                    "manager": mgr.get("name") if mgr else None,
                    "manager_email": mgr.get("email") if mgr else None,
                    "type": leave.get("type"),
                    "type_label": mailer.get_leave_type_label(leave.get("type") or "CL"),
                    "from": leave.get("from"),
                    "to": leave.get("to"),
                    "days": leave.get("days"),
                    "reason": leave.get("reason"),
                }
                pending_summary.append(info)

                target_recipient = (mgr.get("email") if mgr else None) or emp.get("email")
                if target_recipient:
                    sent = mailer.send_leave_pending_reminder_email(
                        leave=leave,
                        employee=emp,
                        manager=mgr,
                    )
                    if sent:
                        reminders_sent.append({
                            "leaveId": r["id"],
                            "employee": emp.get("name"),
                            "to": target_recipient,
                            "type": info["type_label"],
                            "from": leave.get("from"),
                            "to_date": leave.get("to"),
                        })

    return {
        "ok": True,
        "total_pending": len(pending_summary),
        "reminders_sent_count": len(reminders_sent),
        "reminders_sent": reminders_sent,
        "pending_leaves": pending_summary,
    }


@router.get("/api/leaves/pending-status")
def get_pending_leaves_status(request: Request) -> dict[str, Any]:
    """Get list of all pending leave requests and their status without triggering emails."""
    security.user_from_request(request, required=False)

    pending_list = []
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, data FROM app_records WHERE collection = 'leaves'"
        ).fetchall()

        for r in rows:
            leave = r["data"]
            if leave.get("status") == "Pending":
                emp, mgr = mailer.lookup_person_and_manager(conn, leave.get("empId") or "")
                pending_list.append({
                    "id": r["id"],
                    "employee": emp.get("name"),
                    "employee_email": emp.get("email"),
                    "manager": mgr.get("name") if mgr else None,
                    "manager_email": mgr.get("email") if mgr else None,
                    "type": leave.get("type"),
                    "type_label": mailer.get_leave_type_label(leave.get("type") or "CL"),
                    "from": leave.get("from"),
                    "to": leave.get("to"),
                    "days": leave.get("days"),
                    "reason": leave.get("reason"),
                    "status": "Pending",
                })

    return {
        "ok": True,
        "total_pending": len(pending_list),
        "pending_leaves": pending_list,
    }

