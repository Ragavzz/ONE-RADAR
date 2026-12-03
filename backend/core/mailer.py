"""One Radar Email & Task/Leave Notification Service.

Handles SMTP delivery (Mailpit in dev, configurable SMTP in prod) for:
1. Task Allocation: alerts assignee when a task is assigned to them.
2. Overdue Deadlines: alerts assignee and their boss/manager when a task passes its due date.
3. Leave Applications: alerts reporting manager and employee when leave is requested.
4. Leave Decisions: alerts employee and manager when leave is approved, rejected, or cancelled.
5. Leave Pending Reminders: alerts reporting manager about pending leave requests requiring approval.
"""

import email.utils
import logging
import smtplib
from datetime import date, datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

import config
from core import db

log = logging.getLogger("one-radar.mailer")

# Ensure Docker container prefers IPv4 for upstream SMTP hosts
import socket
_orig_getaddrinfo = socket.getaddrinfo

def _ipv4_preferring_getaddrinfo(host, port, *args, **kwargs):
    results = _orig_getaddrinfo(host, port, *args, **kwargs)
    v4 = [r for r in results if r[0] == socket.AF_INET]
    return v4 if v4 else results

socket.getaddrinfo = _ipv4_preferring_getaddrinfo


def _get_smtp_connection() -> smtplib.SMTP:
    """Connect to SMTP (SSL 465, STARTTLS 587, or plain dev port) with authentication."""
    # If a real external host is configured (e.g. smtp.gmail.com), use it directly
    if config.SMTP_HOST and config.SMTP_HOST not in {"172.17.0.1", "127.0.0.1", "localhost", "mailpit"}:
        hosts = [config.SMTP_HOST]
    else:
        hosts = [config.SMTP_HOST, "172.17.0.1", "127.0.0.1", "localhost", "mailpit"]

    seen = set()
    unique_hosts = [h for h in hosts if h and not (h in seen or seen.add(h))]

    # Clean password (strip spaces from Google App Passwords)
    user = config.SMTP_USER.strip() if config.SMTP_USER else ""
    raw_pw = config.SMTP_PASSWORD.strip() if config.SMTP_PASSWORD else ""
    password = raw_pw.replace(" ", "") if "gmail" in (config.SMTP_HOST or "").lower() else raw_pw

    last_err = None
    for host in unique_hosts:
        try:
            if config.SMTP_PORT == 465:
                server = smtplib.SMTP_SSL(host, config.SMTP_PORT, timeout=12)
            else:
                server = smtplib.SMTP(host, config.SMTP_PORT, timeout=12)
                server.ehlo()
                if config.SMTP_TLS:
                    server.starttls()
                    server.ehlo()

            if user and password:
                server.login(user, password)
            return server
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            log.warning("SMTP connection error on %s:%s - %s", host, config.SMTP_PORT, exc)

    raise RuntimeError(f"Could not connect to SMTP server: {last_err}")


def send_email(
    to_addrs: list[str] | str,
    subject: str,
    text_content: str,
    html_content: str | None = None,
    cc_addrs: list[str] | str | None = None,
) -> bool:
    """Send a multi-part HTML + plain text email."""
    if isinstance(to_addrs, str):
        to_addrs = [to_addrs] if to_addrs else []
    if isinstance(cc_addrs, str):
        cc_addrs = [cc_addrs] if cc_addrs else []
    cc_addrs = cc_addrs or []

    # Clean and filter empty emails
    to_list = [e.strip() for e in to_addrs if e and "@" in e]
    cc_list = [e.strip() for e in cc_addrs if e and "@" in e and e.strip() not in to_list]

    if not to_list and not cc_list:
        log.warning("send_email skipped: no valid recipients for subject '%s'", subject)
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = config.SMTP_FROM
    msg["To"] = ", ".join(to_list)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain="oneradar.local")

    # Plain text alternative
    msg.attach(MIMEText(text_content, "plain", "utf-8"))

    # HTML body if provided
    if html_content:
        msg.attach(MIMEText(html_content, "html", "utf-8"))

    all_recipients = to_list + cc_list
    try:
        with _get_smtp_connection() as server:
            server.sendmail(config.SMTP_FROM, all_recipients, msg.as_string())
        log.info(
            "Sent email '%s' to %s (CC: %s)",
            subject,
            to_list,
            cc_list or "none",
        )
        return True
    except Exception as exc:  # noqa: BLE001
        log.error("Failed to send email '%s' to %s: %s", subject, all_recipients, exc)
        return False


def lookup_person_and_manager(conn, identifier: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Resolve an assignee (by email, name, or employee ID) and their reporting manager."""
    ident = str(identifier or "").strip().lower()
    if not ident:
        return {"name": "Unassigned", "email": ""}, None

    # 1. Look in employees collection
    rows = conn.execute(
        "SELECT id, data FROM app_records WHERE collection = 'employees'"
    ).fetchall()
    emps = {r["id"]: r["data"] for r in rows}

    target_emp = None
    for eid, emp in emps.items():
        if (
            eid.lower() == ident
            or (emp.get("email") or "").strip().lower() == ident
            or (emp.get("name") or "").strip().lower() == ident
        ):
            target_emp = emp
            break

    # 2. If not found in employees, check users collection
    if not target_emp:
        u_rows = conn.execute(
            "SELECT id, data FROM app_records WHERE collection = 'users'"
        ).fetchall()
        for r in u_rows:
            u = r["data"]
            if (
                r["id"].lower() == ident
                or (u.get("email") or "").strip().lower() == ident
                or (u.get("name") or "").strip().lower() == ident
            ):
                target_emp = {"name": u.get("name") or ident, "email": u.get("email") or ident}
                break

    if not target_emp:
        # Fallback if raw email or name passed
        is_email = "@" in ident
        return (
            {"name": ident.split("@")[0].title() if is_email else ident, "email": ident if is_email else ""},
            None,
        )

    # 3. Resolve manager
    manager = None
    mgr_id = target_emp.get("managerId")
    if mgr_id and mgr_id in emps:
        manager = {
            "id": mgr_id,
            "name": emps[mgr_id].get("name") or "Manager",
            "email": emps[mgr_id].get("email") or "",
        }

    # If employee has no managerId but isn't the primary Admin, fallback boss to Admin
    if not manager:
        admin_row = conn.execute(
            """SELECT data FROM app_records WHERE collection = 'users'
               AND data->>'role' = 'Admin' ORDER BY id LIMIT 1"""
        ).fetchone()
        if admin_row:
            admin_data = admin_row["data"]
            admin_email = (admin_data.get("email") or "").strip().lower()
            emp_email = (target_emp.get("email") or "").strip().lower()
            if admin_email and admin_email != emp_email:
                manager = {
                    "name": admin_data.get("name") or "Administrator",
                    "email": admin_email,
                }

    return target_emp, manager


def send_bulk_leads_allocated_email(
    leads: list[dict[str, Any]],
    assignee_ident: str,
    manager_name: str = "Manager",
) -> bool:
    """Send summary notification when multiple leads are allocated to a sales rep."""
    with db.connect() as conn:
        assignee, _ = lookup_person_and_manager(conn, assignee_ident)

    assignee_email = assignee.get("email")
    if not assignee_email:
        log.warning("Cannot send bulk leads email: no email found for '%s'", assignee_ident)
        return False

    count = len(leads)
    subject = f"[One Radar] {count} New Lead{'s' if count != 1 else ''} Allocated by {manager_name}"

    rows_html = ""
    for l in leads[:100]:
        co = l.get("company") or "Unnamed Company"
        country = l.get("country") or "-"
        val = f"${int(float(l.get('value', 0))):,}" if l.get("value") else "-"
        stage = l.get("stage") or "Lead"
        next_step = l.get("nextAction") or "First outreach"
        rows_html += f"""<tr>
          <td style="padding:8px;border-bottom:1px solid #f1f5f9;font-weight:600;">{co} <span style="font-size:12px;color:#64748b;">({country})</span></td>
          <td style="padding:8px;border-bottom:1px solid #f1f5f9;">{stage}</td>
          <td style="padding:8px;border-bottom:1px solid #f1f5f9;font-weight:600;">{val}</td>
          <td style="padding:8px;border-bottom:1px solid #f1f5f9;color:#475569;">{next_step}</td>
        </tr>"""

    html_content = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background-color: #f8fafc; color: #1e293b; margin: 0; padding: 24px; }}
    .card {{ max-width: 680px; margin: 0 auto; background: #ffffff; border-radius: 10px; border: 1px solid #e2e8f0; overflow: hidden; }}
    .header {{ background: #047857; color: #ffffff; padding: 20px 24px; }}
    .body {{ padding: 24px; }}
    .btn {{ display: inline-block; background: #047857; color: #ffffff !important; padding: 10px 20px; border-radius: 6px; text-decoration: none; font-weight: 600; margin-top: 16px; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <h1 style="margin:0;font-size:20px;font-weight:600;">One Radar · Lead Batch Allocated</h1>
      <p style="margin:4px 0 0;font-size:13px;opacity:0.9;">{count} sales lead(s) assigned to you by {manager_name}</p>
    </div>
    <div class="body">
      <p>Hello <b>{assignee.get('name', 'Sales Executive')}</b>,</p>
      <p>Your sales manager ({manager_name}) has allocated a batch of <b>{count} lead(s)</b> to you. Please review each lead, log your initial calls/outreach, and plan follow-up schedules:</p>
      <table style="width:100%;border-collapse:collapse;font-size:13px;margin:16px 0;">
        <thead>
          <tr style="background:#f1f5f9;text-align:left;">
            <th style="padding:8px;">Company & Country</th>
            <th style="padding:8px;">Stage</th>
            <th style="padding:8px;">Value / yr</th>
            <th style="padding:8px;">Next Step</th>
          </tr>
        </thead>
        <tbody>
          {rows_html}
        </tbody>
      </table>
      {f'<p style="font-size:12px;color:#64748b;">(Showing first 100 leads of {count})</p>' if count > 100 else ''}
      <a href="{config.APP_URL}" class="btn">Open My Leads in One Radar</a>
    </div>
  </div>
</body>
</html>"""

    text_content = f"Hello {assignee.get('name', 'Team Member')},\n\nYou have been assigned {count} new leads by {manager_name}.\nPlease open One Radar to review and begin outreach.\n{config.APP_URL}"
    return send_email(assignee_email, subject, text_content, html_content)


def send_task_allocated_email(
    task: dict[str, Any],
    assignee_ident: str,
    assigner_name: str = "",
    collection: str = "work",
) -> bool:
    """Send notification email when a task is allocated/assigned to a person."""
    with db.connect() as conn:
        assignee, _ = lookup_person_and_manager(conn, assignee_ident)

    assignee_email = assignee.get("email")
    if not assignee_email:
        log.warning("Cannot send allocation email: no email found for '%s'", assignee_ident)
        return False

    title = task.get("title") or "Untitled Task"
    due_date = task.get("due") or "Not set"
    priority = task.get("priority") or "Normal"
    due_time = task.get("dueTime") or ""
    desc = task.get("desc") or task.get("note") or ""
    assigner = assigner_name or task.get("ownerName") or task.get("owner") or "Management"

    subject = f"[One Radar] New Task Allocated: {title}"

    text_content = f"""Hello {assignee.get('name', 'Team Member')},

You have been allocated a new task in One Radar:

Task: {title}
Due Date: {due_date} {due_time}
Priority: {priority}
Allocated By: {assigner}
{f'Notes: {desc}' if desc else ''}

Please log in to One Radar to take up and complete this task by the scheduled date.
App URL: {config.APP_URL}

Best regards,
One Radar Task System
"""

    pri_badge_style = "background:#fee2e2;color:#991b1b;" if priority in {"High", "Urgent"} else "background:#e0f2fe;color:#075985;"

    html_content = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f8fafc; color: #1e293b; margin: 0; padding: 24px; }}
    .card {{ max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 10px; border: 1px solid #e2e8f0; overflow: hidden; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.05); }}
    .header {{ background: #047857; color: #ffffff; padding: 20px 24px; }}
    .header h1 {{ margin: 0; font-size: 20px; font-weight: 600; letter-spacing: -0.01em; }}
    .header p {{ margin: 4px 0 0; font-size: 13px; opacity: 0.9; }}
    .body {{ padding: 24px; }}
    .task-title {{ font-size: 18px; font-weight: 700; color: #0f172a; margin: 0 0 16px; line-height: 1.4; }}
    .meta-table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; }}
    .meta-table td {{ padding: 8px 0; border-bottom: 1px solid #f1f5f9; font-size: 14px; vertical-align: top; }}
    .meta-table td.label {{ color: #64748b; width: 130px; font-weight: 500; }}
    .meta-table td.value {{ color: #1e293b; font-weight: 600; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 12px; font-weight: 600; {pri_badge_style} }}
    .notes {{ background: #f8fafc; border-left: 4px solid #047857; padding: 12px 16px; border-radius: 0 6px 6px 0; font-size: 13px; margin: 16px 0; color: #334155; }}
    .btn {{ display: inline-block; background: #047857; color: #ffffff !important; padding: 10px 20px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; margin-top: 10px; }}
    .footer {{ padding: 16px 24px; background: #f8fafc; border-top: 1px solid #e2e8f0; font-size: 12px; color: #64748b; text-align: center; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <h1>One Radar · Task Allocated</h1>
      <p>A new task has been allocated to you</p>
    </div>
    <div class="body">
      <div class="task-title">{title}</div>
      <table class="meta-table">
        <tr>
          <td class="label">Due Date:</td>
          <td class="value">{due_date} {due_time}</td>
        </tr>
        <tr>
          <td class="label">Priority:</td>
          <td class="value"><span class="badge">{priority}</span></td>
        </tr>
        <tr>
          <td class="label">Allocated By:</td>
          <td class="value">{assigner}</td>
        </tr>
        <tr>
          <td class="label">System Area:</td>
          <td class="value">{'CRM Deals & Follow-ups' if collection == 'tasks' else 'Workload & To-Dos'}</td>
        </tr>
      </table>
      {f'<div class="notes"><b>Notes:</b> {desc}</div>' if desc else ''}
      <p style="font-size:14px;color:#475569;margin-bottom:20px;">
        Please ensure this task is prioritized and completed according to the due date.
      </p>
      <a href="{config.APP_URL}" class="btn">Open Task in One Radar</a>
    </div>
    <div class="footer">
      This notification was automatically sent by One Radar to {assignee_email}.
    </div>
  </div>
</body>
</html>"""

    return send_email(assignee_email, subject, text_content, html_content)


def send_task_overdue_email(
    task: dict[str, Any],
    assignee: dict[str, Any],
    manager: dict[str, Any] | None,
    days_late: int,
    collection: str = "work",
) -> bool:
    """Send overdue alert email to assignee and escalate to their boss/manager."""
    assignee_email = assignee.get("email")
    if not assignee_email:
        log.warning("Cannot send overdue email: assignee has no email")
        return False

    manager_email = manager.get("email") if manager else None
    manager_name = manager.get("name") if manager else "Reporting Manager"

    title = task.get("title") or "Untitled Task"
    due_date = task.get("due") or "Unknown"
    status = task.get("status") or "Open"
    priority = task.get("priority") or "Normal"

    subject = f"[OVERDUE] Task Deadline Missed: {title} ({days_late}d late)"

    text_content = f"""ATTENTION: TASK DEADLINE MISSED

Hello {assignee.get('name', 'Team Member')},

This is an overdue notification that the following task assigned to you has missed its scheduled deadline:

Task: {title}
Scheduled Due Date: {due_date}
Status: {status} (Pending)
Overdue By: {days_late} day(s) late
Priority: {priority}

{f"Escalated to Boss / Manager: {manager_name} ({manager_email})" if manager_email else "No reporting manager on record."}

You must complete this task based on the scheduled date as soon as possible.
Please log in to One Radar to update the task status or close it upon completion.
App URL: {config.APP_URL}

Best regards,
One Radar Task Compliance & Tracking
"""

    html_content = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f8fafc; color: #1e293b; margin: 0; padding: 24px; }}
    .card {{ max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 10px; border: 1px solid #fecaca; overflow: hidden; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.05); }}
    .header {{ background: #b91c1c; color: #ffffff; padding: 20px 24px; }}
    .header h1 {{ margin: 0; font-size: 20px; font-weight: 600; letter-spacing: -0.01em; }}
    .header p {{ margin: 4px 0 0; font-size: 13px; opacity: 0.95; }}
    .body {{ padding: 24px; }}
    .alert-banner {{ background: #fef2f2; border: 1px solid #fca5a5; color: #991b1b; padding: 12px 16px; border-radius: 8px; font-size: 14px; font-weight: 600; margin-bottom: 20px; }}
    .task-title {{ font-size: 18px; font-weight: 700; color: #0f172a; margin: 0 0 16px; line-height: 1.4; }}
    .meta-table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; }}
    .meta-table td {{ padding: 8px 0; border-bottom: 1px solid #f1f5f9; font-size: 14px; vertical-align: top; }}
    .meta-table td.label {{ color: #64748b; width: 140px; font-weight: 500; }}
    .meta-table td.value {{ color: #1e293b; font-weight: 600; }}
    .late-chip {{ display: inline-block; background: #fee2e2; color: #991b1b; padding: 2px 8px; border-radius: 4px; font-size: 12px; font-weight: 700; }}
    .escalation-box {{ background: #fffbeb; border: 1px solid #fcd34d; border-left: 4px solid #f59e0b; padding: 12px 16px; border-radius: 0 6px 6px 0; font-size: 13px; margin: 16px 0; color: #92400e; }}
    .btn {{ display: inline-block; background: #b91c1c; color: #ffffff !important; padding: 10px 20px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; margin-top: 10px; }}
    .footer {{ padding: 16px 24px; background: #f8fafc; border-top: 1px solid #e2e8f0; font-size: 12px; color: #64748b; line-height: 1.5; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <h1>⚠️ One Radar · Task Overdue Alert</h1>
      <p>Deadline missed — immediate action required</p>
    </div>
    <div class="body">
      <div class="alert-banner">
        ⚠️ This task is {days_late} day(s) past its scheduled completion date!
      </div>
      <div class="task-title">{title}</div>
      <table class="meta-table">
        <tr>
          <td class="label">Scheduled Deadline:</td>
          <td class="value">{due_date}</td>
        </tr>
        <tr>
          <td class="label">Delay:</td>
          <td class="value"><span class="late-chip">{days_late} day(s) late</span></td>
        </tr>
        <tr>
          <td class="label">Current Status:</td>
          <td class="value" style="color:#b91c1c;">{status} (Pending)</td>
        </tr>
        <tr>
          <td class="label">Assigned Person:</td>
          <td class="value">{assignee.get('name', assignee_email)} ({assignee_email})</td>
        </tr>
        <tr>
          <td class="label">Priority:</td>
          <td class="value">{priority}</td>
        </tr>
      </table>

      {f'''<div class="escalation-box">
        <b>Manager Escalation Notice:</b><br>
        This missed deadline notification has been copied to reporting manager <b>{manager_name}</b> ({manager_email}).
      </div>''' if manager_email else ''}

      <p style="font-size:14px;color:#475569;margin-bottom:20px;">
        Please complete this task based on the scheduled date. Once finished, update or mark the task as done in One Radar.
      </p>
      <a href="{config.APP_URL}" class="btn">View & Complete Task</a>
    </div>
    <div class="footer">
      Sent to assignee: <b>{assignee_email}</b>{f" · CC'd to boss/manager: <b>{manager_email}</b>" if manager_email else ""}<br>
      One Radar Task Tracking System
    </div>
  </div>
</body>
</html>"""

    # Send to assignee, CC manager/boss
    cc = [manager_email] if manager_email else []
    return send_email(assignee_email, subject, text_content, html_content, cc_addrs=cc)


# ==============================================================================
# HRMS Leave Notifications
# ==============================================================================

LEAVE_TYPE_NAMES: dict[str, str] = {
    "CL": "Casual leave",
    "SL": "Sick leave",
    "EL": "Earned leave",
    "ML": "Maternity leave",
    "PL": "Paternity leave",
    "CO": "Compensatory off",
    "LOP": "Loss of pay",
}


def get_leave_type_label(leave_type: str) -> str:
    """Return friendly display label for leave type code."""
    raw = str(leave_type or "").strip()
    return LEAVE_TYPE_NAMES.get(raw.upper(), raw) if raw else "Casual leave"


def send_leave_requested_email(
    leave: dict[str, Any],
    employee: dict[str, Any],
    manager: dict[str, Any] | None,
) -> bool:
    """Send notification email when an employee submits a new leave request.

    Notifies the employee's reporting manager (with CC to employee).
    """
    emp_name = employee.get("name") or "Team Member"
    emp_email = (employee.get("email") or "").strip()
    emp_desig = employee.get("designation") or employee.get("code") or "Employee"

    manager_name = (manager.get("name") if manager else None) or "Reporting Manager"
    manager_email = (manager.get("email") if manager else "").strip()

    # Manager is primary recipient; CC employee
    to_addrs = [manager_email] if manager_email else ([emp_email] if emp_email else [])
    cc_addrs = [emp_email] if manager_email and emp_email and emp_email != manager_email else []

    if not to_addrs:
        log.warning("send_leave_requested_email skipped: no recipient email for employee %s", emp_name)
        return False

    raw_type = leave.get("type") or "CL"
    type_label = get_leave_type_label(raw_type)
    from_date = leave.get("from") or "Unknown"
    to_date = leave.get("to") or from_date
    dates_str = f"{from_date} to {to_date}" if from_date != to_date else from_date
    days = leave.get("days", 1)
    half = bool(leave.get("half", False))
    half_str = " · Half day" if half else ""
    duration_str = f"{days} day{'s' if days != 1 else ''}{half_str}"
    reason = leave.get("reason") or ""

    subject = f"[One Radar] Leave Application: {emp_name} – {type_label} ({duration_str})"

    text_content = f"""ONE RADAR HRMS · LEAVE APPLICATION

Hello {manager_name},

A new leave request has been submitted by {emp_name} ({emp_desig}):

Employee: {emp_name} ({emp_email})
Leave Type: {type_label}
Dates: {dates_str}
Duration: {duration_str}
Reason: {reason or 'Not specified'}
Status: Pending Approval

Please log in to One Radar to review and approve or reject this leave request:
App URL: {config.APP_URL}

Best regards,
One Radar HRMS
"""

    html_content = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f8fafc; color: #1e293b; margin: 0; padding: 24px; }}
    .card {{ max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 10px; border: 1px solid #e2e8f0; overflow: hidden; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.05); }}
    .header {{ background: #047857; color: #ffffff; padding: 20px 24px; }}
    .header h1 {{ margin: 0; font-size: 20px; font-weight: 600; letter-spacing: -0.01em; }}
    .header p {{ margin: 4px 0 0; font-size: 13px; opacity: 0.9; }}
    .body {{ padding: 24px; }}
    .banner {{ background: #f0fdf4; border: 1px solid #bbf7d0; color: #166534; padding: 12px 16px; border-radius: 8px; font-size: 14px; font-weight: 600; margin-bottom: 20px; }}
    .leave-title {{ font-size: 18px; font-weight: 700; color: #0f172a; margin: 0 0 16px; line-height: 1.4; }}
    .meta-table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; }}
    .meta-table td {{ padding: 8px 0; border-bottom: 1px solid #f1f5f9; font-size: 14px; vertical-align: top; }}
    .meta-table td.label {{ color: #64748b; width: 140px; font-weight: 500; }}
    .meta-table td.value {{ color: #1e293b; font-weight: 600; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 12px; font-weight: 600; background: #fef3c7; color: #92400e; }}
    .notes {{ background: #f8fafc; border-left: 4px solid #047857; padding: 12px 16px; border-radius: 0 6px 6px 0; font-size: 13px; margin: 16px 0; color: #334155; }}
    .btn {{ display: inline-block; background: #047857; color: #ffffff !important; padding: 10px 20px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; margin-top: 10px; }}
    .footer {{ padding: 16px 24px; background: #f8fafc; border-top: 1px solid #e2e8f0; font-size: 12px; color: #64748b; line-height: 1.5; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <h1>One Radar · Leave Application</h1>
      <p>A new leave request is awaiting manager approval</p>
    </div>
    <div class="body">
      <div class="banner">
        📝 New leave request submitted by {emp_name}
      </div>
      <div class="leave-title">{type_label} · {duration_str}</div>
      <table class="meta-table">
        <tr>
          <td class="label">Employee:</td>
          <td class="value">{emp_name} <span style="font-weight: normal; color: #64748b;">({emp_desig})</span></td>
        </tr>
        <tr>
          <td class="label">Leave Type:</td>
          <td class="value">{type_label}</td>
        </tr>
        <tr>
          <td class="label">Dates:</td>
          <td class="value">{dates_str}</td>
        </tr>
        <tr>
          <td class="label">Total Duration:</td>
          <td class="value">{duration_str}</td>
        </tr>
        <tr>
          <td class="label">Current Status:</td>
          <td class="value"><span class="badge">Pending Approval</span></td>
        </tr>
        {f'''<tr>
          <td class="label">Reporting Manager:</td>
          <td class="value">{manager_name} ({manager_email})</td>
        </tr>''' if manager_email else ''}
      </table>
      {f'<div class="notes"><b>Reason:</b> {reason}</div>' if reason else ''}
      <p style="font-size:14px;color:#475569;margin-bottom:20px;">
        Please review and action this leave request in One Radar.
      </p>
      <a href="{config.APP_URL}" class="btn">Review Leave Request in One Radar</a>
    </div>
    <div class="footer">
      Sent to manager: <b>{manager_email or emp_email}</b>{f" · CC'd to employee: <b>{emp_email}</b>" if cc_addrs else ""}<br>
      One Radar HRMS Leave System
    </div>
  </div>
</body>
</html>"""

    return send_email(to_addrs, subject, text_content, html_content, cc_addrs=cc_addrs)


def send_leave_decision_email(
    leave: dict[str, Any],
    employee: dict[str, Any],
    manager: dict[str, Any] | None,
    decider_name: str = "",
) -> bool:
    """Send notification email when a leave request is Approved, Rejected, or Cancelled.

    Notifies the employee (with CC to reporting manager).
    """
    emp_name = employee.get("name") or "Team Member"
    emp_email = (employee.get("email") or "").strip()
    if not emp_email:
        log.warning("send_leave_decision_email skipped: employee has no email (%s)", emp_name)
        return False

    manager_email = (manager.get("email") if manager else "").strip()
    cc_addrs = [manager_email] if manager_email and manager_email != emp_email else []

    status_raw = str(leave.get("status") or "Approved").strip().capitalize()
    status = status_raw if status_raw in {"Approved", "Rejected", "Cancelled"} else "Approved"

    raw_type = leave.get("type") or "CL"
    type_label = get_leave_type_label(raw_type)
    from_date = leave.get("from") or "Unknown"
    to_date = leave.get("to") or from_date
    dates_str = f"{from_date} to {to_date}" if from_date != to_date else from_date
    days = leave.get("days", 1)
    half = bool(leave.get("half", False))
    half_str = " · Half day" if half else ""
    duration_str = f"{days} day{'s' if days != 1 else ''}{half_str}"
    reason = leave.get("reason") or ""
    decider = decider_name or leave.get("decidedBy") or "Management"
    decided_at = leave.get("decidedAt") or ""

    if status == "Approved":
        header_color = "#047857"
        header_title = "One Radar · Leave Approved"
        header_desc = "Your leave request has been approved"
        badge_style = "background:#d1fae5;color:#065f46;"
        banner_html = f"✅ <b>Good news!</b> Your leave request has been approved by <b>{decider}</b>."
        subject = f"[One Radar] Leave Approved: {type_label} ({dates_str})"
    elif status == "Rejected":
        header_color = "#b91c1c"
        header_title = "One Radar · Leave Rejected"
        header_desc = "Your leave request was not approved"
        badge_style = "background:#fee2e2;color:#991b1b;"
        banner_html = f"❌ Your leave request has been rejected by <b>{decider}</b>."
        subject = f"[One Radar] Leave Rejected: {type_label} ({dates_str})"
    else:  # Cancelled
        header_color = "#475569"
        header_title = "One Radar · Leave Cancelled"
        header_desc = "Leave request has been cancelled"
        badge_style = "background:#f1f5f9;color:#334155;"
        banner_html = f"ℹ️ The leave request for {dates_str} has been cancelled by <b>{decider}</b>."
        subject = f"[One Radar] Leave Cancelled: {type_label} ({dates_str})"

    text_content = f"""ONE RADAR HRMS · LEAVE {status.upper()}

Hello {emp_name},

Your leave request for {dates_str} has been {status.lower()} by {decider}.

Leave Details:
Leave Type: {type_label}
Dates: {dates_str}
Duration: {duration_str}
Reason: {reason or '—'}
Status: {status}
Actioned By: {decider}
{f'Actioned At: {decided_at}' if decided_at else ''}

App URL: {config.APP_URL}

Best regards,
One Radar HRMS
"""

    html_content = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f8fafc; color: #1e293b; margin: 0; padding: 24px; }}
    .card {{ max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 10px; border: 1px solid #e2e8f0; overflow: hidden; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.05); }}
    .header {{ background: {header_color}; color: #ffffff; padding: 20px 24px; }}
    .header h1 {{ margin: 0; font-size: 20px; font-weight: 600; letter-spacing: -0.01em; }}
    .header p {{ margin: 4px 0 0; font-size: 13px; opacity: 0.9; }}
    .body {{ padding: 24px; }}
    .banner {{ background: #f8fafc; border: 1px solid #e2e8f0; padding: 12px 16px; border-radius: 8px; font-size: 14px; margin-bottom: 20px; }}
    .leave-title {{ font-size: 18px; font-weight: 700; color: #0f172a; margin: 0 0 16px; line-height: 1.4; }}
    .meta-table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; }}
    .meta-table td {{ padding: 8px 0; border-bottom: 1px solid #f1f5f9; font-size: 14px; vertical-align: top; }}
    .meta-table td.label {{ color: #64748b; width: 140px; font-weight: 500; }}
    .meta-table td.value {{ color: #1e293b; font-weight: 600; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 12px; font-weight: 600; {badge_style} }}
    .notes {{ background: #f8fafc; border-left: 4px solid {header_color}; padding: 12px 16px; border-radius: 0 6px 6px 0; font-size: 13px; margin: 16px 0; color: #334155; }}
    .btn {{ display: inline-block; background: {header_color}; color: #ffffff !important; padding: 10px 20px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; margin-top: 10px; }}
    .footer {{ padding: 16px 24px; background: #f8fafc; border-top: 1px solid #e2e8f0; font-size: 12px; color: #64748b; line-height: 1.5; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <h1>{header_title}</h1>
      <p>{header_desc}</p>
    </div>
    <div class="body">
      <div class="banner">
        {banner_html}
      </div>
      <div class="leave-title">{type_label} · {duration_str}</div>
      <table class="meta-table">
        <tr>
          <td class="label">Employee:</td>
          <td class="value">{emp_name}</td>
        </tr>
        <tr>
          <td class="label">Leave Type:</td>
          <td class="value">{type_label}</td>
        </tr>
        <tr>
          <td class="label">Dates:</td>
          <td class="value">{dates_str}</td>
        </tr>
        <tr>
          <td class="label">Total Duration:</td>
          <td class="value">{duration_str}</td>
        </tr>
        <tr>
          <td class="label">Status:</td>
          <td class="value"><span class="badge">{status}</span></td>
        </tr>
        <tr>
          <td class="label">Actioned By:</td>
          <td class="value">{decider}</td>
        </tr>
      </table>
      {f'<div class="notes"><b>Reason:</b> {reason}</div>' if reason else ''}
      <a href="{config.APP_URL}" class="btn">Open One Radar HRMS</a>
    </div>
    <div class="footer">
      Sent to employee: <b>{emp_email}</b>{f" · CC'd to manager: <b>{manager_email}</b>" if cc_addrs else ""}<br>
      One Radar HRMS Leave System
    </div>
  </div>
</body>
</html>"""

    return send_email(emp_email, subject, text_content, html_content, cc_addrs=cc_addrs)


def send_leave_pending_reminder_email(
    leave: dict[str, Any],
    employee: dict[str, Any],
    manager: dict[str, Any] | None,
) -> bool:
    """Send reminder email to reporting manager for a pending leave request awaiting decision."""
    emp_name = employee.get("name") or "Team Member"
    emp_email = (employee.get("email") or "").strip()
    manager_name = (manager.get("name") if manager else None) or "Reporting Manager"
    manager_email = (manager.get("email") if manager else "").strip()

    to_addrs = [manager_email] if manager_email else ([emp_email] if emp_email else [])
    cc_addrs = [emp_email] if manager_email and emp_email and emp_email != manager_email else []

    if not to_addrs:
        return False

    raw_type = leave.get("type") or "CL"
    type_label = get_leave_type_label(raw_type)
    from_date = leave.get("from") or "Unknown"
    to_date = leave.get("to") or from_date
    dates_str = f"{from_date} to {to_date}" if from_date != to_date else from_date
    days = leave.get("days", 1)
    half = bool(leave.get("half", False))
    half_str = " · Half day" if half else ""
    duration_str = f"{days} day{'s' if days != 1 else ''}{half_str}"
    reason = leave.get("reason") or "Not specified"

    subject = f"[REMINDER] Pending Leave Request: {emp_name} – {type_label} ({duration_str})"

    text_content = f"""ONE RADAR HRMS · PENDING LEAVE REMINDER

Hello {manager_name},

This is a reminder that a leave request submitted by {emp_name} is still pending your review and approval:

Employee: {emp_name} ({emp_email})
Leave Type: {type_label}
Dates: {dates_str} ({duration_str})
Reason: {reason}
Status: Pending Approval

Please log in to One Radar to take action:
App URL: {config.APP_URL}

Best regards,
One Radar HRMS
"""

    html_content = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f8fafc; color: #1e293b; margin: 0; padding: 24px; }}
    .card {{ max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 10px; border: 1px solid #fde68a; overflow: hidden; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.05); }}
    .header {{ background: #d97706; color: #ffffff; padding: 20px 24px; }}
    .header h1 {{ margin: 0; font-size: 20px; font-weight: 600; letter-spacing: -0.01em; }}
    .header p {{ margin: 4px 0 0; font-size: 13px; opacity: 0.95; }}
    .body {{ padding: 24px; }}
    .banner {{ background: #fffbeb; border: 1px solid #fcd34d; color: #92400e; padding: 12px 16px; border-radius: 8px; font-size: 14px; font-weight: 600; margin-bottom: 20px; }}
    .leave-title {{ font-size: 18px; font-weight: 700; color: #0f172a; margin: 0 0 16px; line-height: 1.4; }}
    .meta-table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; }}
    .meta-table td {{ padding: 8px 0; border-bottom: 1px solid #f1f5f9; font-size: 14px; vertical-align: top; }}
    .meta-table td.label {{ color: #64748b; width: 140px; font-weight: 500; }}
    .meta-table td.value {{ color: #1e293b; font-weight: 600; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 12px; font-weight: 600; background: #fef3c7; color: #92400e; }}
    .notes {{ background: #f8fafc; border-left: 4px solid #d97706; padding: 12px 16px; border-radius: 0 6px 6px 0; font-size: 13px; margin: 16px 0; color: #334155; }}
    .btn {{ display: inline-block; background: #d97706; color: #ffffff !important; padding: 10px 20px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; margin-top: 10px; }}
    .footer {{ padding: 16px 24px; background: #f8fafc; border-top: 1px solid #e2e8f0; font-size: 12px; color: #64748b; line-height: 1.5; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <h1>🔔 One Radar · Leave Approval Reminder</h1>
      <p>Pending leave request awaiting manager decision</p>
    </div>
    <div class="body">
      <div class="banner">
        ⚠️ Reminder: Leave request by {emp_name} requires your review and approval.
      </div>
      <div class="leave-title">{type_label} · {duration_str}</div>
      <table class="meta-table">
        <tr>
          <td class="label">Employee:</td>
          <td class="value">{emp_name}</td>
        </tr>
        <tr>
          <td class="label">Leave Type:</td>
          <td class="value">{type_label}</td>
        </tr>
        <tr>
          <td class="label">Dates:</td>
          <td class="value">{dates_str}</td>
        </tr>
        <tr>
          <td class="label">Total Duration:</td>
          <td class="value">{duration_str}</td>
        </tr>
        <tr>
          <td class="label">Current Status:</td>
          <td class="value"><span class="badge">Pending Approval</span></td>
        </tr>
      </table>
      {f'<div class="notes"><b>Reason:</b> {reason}</div>' if reason else ''}
      <p style="font-size:14px;color:#475569;margin-bottom:20px;">
        Please log in to One Radar to approve or reject this leave request.
      </p>
      <a href="{config.APP_URL}" class="btn">Review in One Radar</a>
    </div>
    <div class="footer">
      Sent to manager: <b>{manager_email or emp_email}</b>{f" · CC'd to employee: <b>{emp_email}</b>" if cc_addrs else ""}<br>
      One Radar HRMS Leave System
    </div>
  </div>
</body>
</html>"""

    return send_email(to_addrs, subject, text_content, html_content, cc_addrs=cc_addrs)


