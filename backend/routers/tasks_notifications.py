"""API endpoints for Task Allocation and Overdue Deadline notifications."""

import logging
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from psycopg.types.json import Jsonb

from core import db, mailer, security

log = logging.getLogger("one-radar.tasks")
router = APIRouter(tags=["tasks"])


def get_today_str() -> str:
    """Return ISO date string for today."""
    return date.today().isoformat()


@router.post("/api/tasks/notify-allocation")
def notify_task_allocation(request: Request, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Send allocation notification when a task is assigned to a team member."""
    user = security.user_from_request(request, required=False) or {}
    task_id = payload.get("taskId") or payload.get("id") or ""
    assignee = payload.get("assignee") or payload.get("owner") or ""
    title = payload.get("title") or ""
    collection = payload.get("collection") or "work"

    if not assignee:
        return {"ok": False, "detail": "No assignee specified"}

    task_data = {
        "id": task_id,
        "title": title or payload.get("title") or "New Task",
        "due": payload.get("due") or "",
        "dueTime": payload.get("dueTime") or "",
        "priority": payload.get("priority") or "Normal",
        "desc": payload.get("desc") or payload.get("note") or "",
        "ownerName": user.get("name") or "Management",
    }

    sent = mailer.send_task_allocated_email(
        task=task_data,
        assignee_ident=assignee,
        assigner_name=user.get("name") or "Management",
        collection=collection,
    )
    return {"ok": sent, "assignee": assignee}


@router.post("/api/tasks/check-overdue")
def check_overdue_tasks(request: Request, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """Check for missed deadlines across all work and CRM tasks.

    Sends overdue email to the assigned team member and escalates/copies their boss/manager.
    """
    user = security.user_from_request(request, required=False) or {}
    force = bool(payload.get("force", False))
    today_str = get_today_str()
    today_dt = date.today()

    notifications_sent = []
    overdue_summary = []

    with db.connect() as conn:
        # 1. Scan Work items (collection = 'work')
        work_rows = conn.execute(
            "SELECT id, data FROM app_records WHERE collection = 'work'"
        ).fetchall()

        for r in work_rows:
            task = r["data"]
            due = task.get("due")
            status = task.get("status")

            if due and due < today_str and status != "Done":
                try:
                    due_dt = datetime.strptime(due[:10], "%Y-%m-%d").date()
                    days_late = (today_dt - due_dt).days
                except Exception:
                    days_late = 1

                assignee_ident = task.get("assignee") or task.get("owner") or ""
                assignee, manager = mailer.lookup_person_and_manager(conn, assignee_ident)

                last_notified = task.get("lastOverdueNotified")
                should_notify = force or (last_notified != today_str)

                overdue_info = {
                    "id": r["id"],
                    "collection": "work",
                    "title": task.get("title"),
                    "due": due,
                    "days_late": days_late,
                    "status": status,
                    "assignee": assignee.get("name"),
                    "assignee_email": assignee.get("email"),
                    "manager": manager.get("name") if manager else None,
                    "manager_email": manager.get("email") if manager else None,
                    "notified_today": last_notified == today_str,
                }
                overdue_summary.append(overdue_info)

                if should_notify and assignee.get("email"):
                    sent = mailer.send_task_overdue_email(
                        task=task,
                        assignee=assignee,
                        manager=manager,
                        days_late=days_late,
                        collection="work",
                    )
                    if sent:
                        # Update task with notification timestamp
                        task["lastOverdueNotified"] = today_str
                        conn.execute(
                            "UPDATE app_records SET data = %s, updated_at = now() WHERE collection = 'work' AND id = %s",
                            (Jsonb(task), r["id"]),
                        )
                        notifications_sent.append({
                            "taskId": r["id"],
                            "title": task.get("title"),
                            "to": assignee.get("email"),
                            "manager_cc": manager.get("email") if manager else None,
                            "days_late": days_late,
                        })

        # 2. Scan CRM Tasks (collection = 'tasks')
        crm_rows = conn.execute(
            "SELECT id, data FROM app_records WHERE collection = 'tasks'"
        ).fetchall()

        for r in crm_rows:
            task = r["data"]
            due = task.get("due")
            status = task.get("status")

            if due and due < today_str and status != "Done":
                try:
                    due_dt = datetime.strptime(due[:10], "%Y-%m-%d").date()
                    days_late = (today_dt - due_dt).days
                except Exception:
                    days_late = 1

                owner_ident = task.get("owner") or ""
                assignee, manager = mailer.lookup_person_and_manager(conn, owner_ident)

                last_notified = task.get("lastOverdueNotified")
                should_notify = force or (last_notified != today_str)

                overdue_info = {
                    "id": r["id"],
                    "collection": "tasks",
                    "title": task.get("title"),
                    "due": due,
                    "days_late": days_late,
                    "status": status,
                    "assignee": assignee.get("name"),
                    "assignee_email": assignee.get("email"),
                    "manager": manager.get("name") if manager else None,
                    "manager_email": manager.get("email") if manager else None,
                    "notified_today": last_notified == today_str,
                }
                overdue_summary.append(overdue_info)

                if should_notify and assignee.get("email"):
                    sent = mailer.send_task_overdue_email(
                        task=task,
                        assignee=assignee,
                        manager=manager,
                        days_late=days_late,
                        collection="tasks",
                    )
                    if sent:
                        task["lastOverdueNotified"] = today_str
                        conn.execute(
                            "UPDATE app_records SET data = %s, updated_at = now() WHERE collection = 'tasks' AND id = %s",
                            (Jsonb(task), r["id"]),
                        )
                        notifications_sent.append({
                            "taskId": r["id"],
                            "title": task.get("title"),
                            "to": assignee.get("email"),
                            "manager_cc": manager.get("email") if manager else None,
                            "days_late": days_late,
                        })

    return {
        "ok": True,
        "today": today_str,
        "total_overdue": len(overdue_summary),
        "notifications_sent_count": len(notifications_sent),
        "notifications_sent": notifications_sent,
        "overdue_tasks": overdue_summary,
    }


@router.get("/api/tasks/overdue-status")
def get_overdue_status(request: Request) -> dict[str, Any]:
    """Get list of all overdue tasks and notification state without triggering emails."""
    user = security.user_from_request(request, required=False) or {}
    today_str = get_today_str()
    today_dt = date.today()
    overdue_list = []

    with db.connect() as conn:
        for col in ["work", "tasks"]:
            rows = conn.execute(
                f"SELECT id, data FROM app_records WHERE collection = '{col}'"
            ).fetchall()
            for r in rows:
                t = r["data"]
                due = t.get("due")
                status = t.get("status")
                if due and due < today_str and status != "Done":
                    try:
                        due_dt = datetime.strptime(due[:10], "%Y-%m-%d").date()
                        days_late = (today_dt - due_dt).days
                    except Exception:
                        days_late = 1

                    ident = t.get("assignee") if col == "work" else t.get("owner")
                    assignee, manager = mailer.lookup_person_and_manager(conn, ident or "")
                    overdue_list.append({
                        "id": r["id"],
                        "collection": col,
                        "title": t.get("title"),
                        "due": due,
                        "days_late": days_late,
                        "status": status,
                        "assignee": assignee.get("name"),
                        "assignee_email": assignee.get("email"),
                        "manager": manager.get("name") if manager else None,
                        "manager_email": manager.get("email") if manager else None,
                        "last_notified": t.get("lastOverdueNotified"),
                    })

    return {
        "ok": True,
        "today": today_str,
        "count": len(overdue_list),
        "overdue": overdue_list,
    }


@router.post("/api/leads/bulk-assign")
def bulk_assign_leads(request: Request, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Bulk assign leads (any batch size) to a sales executive with email notification."""
    user = security.user_from_request(request, required=False) or {}
    lead_ids = payload.get("leadIds") or []
    new_owner = (payload.get("owner") or "").strip()
    manager_name = payload.get("managerName") or user.get("name") or "Sales Manager"

    if not lead_ids:
        raise HTTPException(status_code=400, detail="No lead IDs provided")
    if not new_owner:
        raise HTTPException(status_code=400, detail="No owner specified")

    today_str = get_today_str()
    updated_leads = []

    with db.connect() as conn:
        for lid in lead_ids:
            row = conn.execute(
                "SELECT data FROM app_records WHERE collection = 'leads' AND id = %s",
                (lid,)
            ).fetchone()
            if not row:
                continue

            lead = dict(row["data"])
            lead["owner"] = new_owner
            lead["updatedAt"] = datetime.now().isoformat()

            # Prepend assignment log note
            log_entries = lead.get("log") or []
            log_entries.insert(0, {
                "date": today_str,
                "type": "Note",
                "note": f"Lead assigned to {new_owner} by {manager_name}",
                "by": manager_name,
            })
            lead["log"] = log_entries
            lead["id"] = lid

            conn.execute(
                "UPDATE app_records SET data = %s, updated_at = now() WHERE collection = 'leads' AND id = %s",
                (Jsonb(lead), lid)
            )
            updated_leads.append(lead)

    # Send summary email notification to newly assigned sales rep
    if updated_leads:
        try:
            mailer.send_bulk_leads_allocated_email(
                leads=updated_leads,
                assignee_ident=new_owner,
                manager_name=manager_name,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("Bulk leads email notification failed: %s", exc)

    return {
        "ok": True,
        "count": len(updated_leads),
        "owner": new_owner,
        "updatedLeads": updated_leads,
    }

