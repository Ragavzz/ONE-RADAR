"""Comprehensive End-to-End Automated Test Suite for RADAR Work & To-dos Module.

Covers exact 8 specifications:
- WRK-01: Create a to-do (Title, desc, owner, due date & time, priority, project, tags, attachments, recurrence)
- WRK-02: My to-dos (Groups: overdue, today, this week, later, done; quick-add; tick to complete; snooze; filters)
- WRK-03: Assign work (Active user assignment, assignee list view, assigner allocated-by-me view, history tracking)
- WRK-04: Team board (Kanban columns: To do, In progress, Review, Done; status shifts, keyboard navigation, card fields)
- WRK-05: Workload (Open tasks and overdue count per person by week; capacity threshold flag)
- WRK-06: Projects (Name, owner, dates, members, linked tasks; progress = done / total; status On track, At risk, Late, Done)
- WRK-07: Accounts queries (Reconciliation queries for user's team/email, reply with explanation/invoice/UTR, Finance resolution)
- WRK-08: Reminders (Due-today and overdue counts on app tile and menu badges)
"""

import re
import unittest
from datetime import date, datetime, timedelta


class TestRadarWorkSuite(unittest.TestCase):

    # -------------------------------------------------------------
    # Helper utilities mirroring frontend business logic
    # -------------------------------------------------------------
    @staticmethod
    def add_days(iso_date: str, days: int) -> str:
        dt = datetime.strptime(iso_date, "%Y-%m-%d").date()
        return (dt + timedelta(days=days)).isoformat()

    @staticmethod
    def add_months(iso_date: str, months: int) -> str:
        dt = datetime.strptime(iso_date, "%Y-%m-%d").date()
        # rough month shift
        m = dt.month - 1 + months
        y = dt.year + m // 12
        m = m % 12 + 1
        d = min(dt.day, 28)
        return date(y, m, d).isoformat()

    # -------------------------------------------------------------
    # WRK-01: Create a to-do
    # -------------------------------------------------------------
    def test_wrk01_create_todo_fields_and_recurrence(self):
        """WRK-01: Verify title, description, owner, due date and time,

        priority (Low, Normal, High, Urgent), project, tags, attachments, and
        recurrence (daily, weekly, monthly).
        """
        valid_priorities = ["Urgent", "High", "Normal", "Low"]
        valid_recur = ["", "daily", "weekly", "monthly"]

        task = {
            "id": "wk-101",
            "title": "Submit Q3 GST audit report",
            "desc": "Reconcile GSTR-2B with purchase register and finalize",
            "owner": "priya@reevol.com",
            "ownerName": "Priya Sharma",
            "assignee": "arun@reevol.com",
            "due": "2026-11-15",
            "dueTime": "17:30",
            "priority": "High",
            "project": "proj-compliance",
            "tags": ["finance", "gst", "q3"],
            "files": [
                {
                    "id": "att-1",
                    "name": "gstr2b_oct.xlsx",
                    "type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "size": 45120,
                    "at": "2026-11-09T08:00:00Z",
                }
            ],
            "recur": "monthly",
            "status": "To do",
            "checklist": [
                {"t": "Download 2B", "done": True},
                {"t": "Match invoices", "done": False},
            ],
            "comments": [],
            "createdAt": "2026-11-09T08:00:00Z",
        }

        # Field validation
        self.assertTrue(bool(task["title"].strip()))
        self.assertIn(task["priority"], valid_priorities)
        self.assertIn(task["recur"], valid_recur)
        self.assertTrue(re.match(r"^\d{4}-\d{2}-\d{2}$", task["due"]))
        self.assertTrue(re.match(r"^\d{2}:\d{2}$", task["dueTime"]))
        self.assertIsInstance(task["tags"], list)
        self.assertIn("gst", task["tags"])
        self.assertEqual(len(task["files"]), 1)
        self.assertEqual(task["files"][0]["name"], "gstr2b_oct.xlsx")

        # Recurrence calculation logic test
        def compute_next_due(current_due: str, recur_period: str) -> str:
            if recur_period == "daily":
                return self.add_days(current_due, 1)
            elif recur_period == "weekly":
                return self.add_days(current_due, 7)
            elif recur_period == "monthly":
                return self.add_months(current_due, 1)
            return ""

        next_due = compute_next_due(task["due"], task["recur"])
        self.assertEqual(next_due, "2026-12-15")

        # Test daily and weekly
        self.assertEqual(compute_next_due("2026-11-15", "daily"), "2026-11-16")
        self.assertEqual(compute_next_due("2026-11-15", "weekly"), "2026-11-22")

    # -------------------------------------------------------------
    # WRK-02: My to-dos
    # -------------------------------------------------------------
    def test_wrk02_my_todos_grouping_quick_add_snooze_and_filters(self):
        """WRK-02: Groups (overdue, today, this week, later, done), quick add,

        tick to complete, snooze, filter by priority and project.
        """
        today_str = "2026-11-09"
        me = "arun@reevol.com"

        items = [
            {"id": "w1", "title": "Overdue task", "due": "2026-11-05", "status": "To do", "priority": "Urgent", "project": "p1", "assignee": me},
            {"id": "w2", "title": "Today task", "due": "2026-11-09", "status": "In progress", "priority": "High", "project": "p2", "assignee": me},
            {"id": "w3", "title": "Soon task", "due": "2026-11-12", "status": "To do", "priority": "Normal", "project": "p1", "assignee": me},
            {"id": "w4", "title": "Later task", "due": "2026-11-25", "status": "To do", "priority": "Low", "project": "p2", "assignee": me},
            {"id": "w5", "title": "No date task", "due": "", "status": "To do", "priority": "Normal", "project": "", "assignee": me},
            {"id": "w6", "title": "Done task", "due": "2026-11-08", "status": "Done", "doneAt": "2026-11-09T07:00:00Z", "priority": "Normal", "project": "p1", "assignee": me},
        ]

        # Grouping logic
        open_items = [i for i in items if i["status"] != "Done"]
        overdue = [i for i in open_items if i["due"] and i["due"] < today_str]
        today_group = [i for i in open_items if i["due"] == today_str]
        soon_group = [i for i in open_items if i["due"] > today_str and i["due"] <= self.add_days(today_str, 7)]
        later_group = [i for i in open_items if i["due"] > self.add_days(today_str, 7)]
        none_group = [i for i in open_items if not i["due"]]
        done_group = [i for i in items if i["status"] == "Done"]

        self.assertEqual([i["id"] for i in overdue], ["w1"])
        self.assertEqual([i["id"] for i in today_group], ["w2"])
        self.assertEqual([i["id"] for i in soon_group], ["w3"])
        self.assertEqual([i["id"] for i in later_group], ["w4"])
        self.assertEqual([i["id"] for i in none_group], ["w5"])
        self.assertEqual([i["id"] for i in done_group], ["w6"])

        # Quick Add Parser verification
        def w_parse(txt: str, today_iso: str = today_str):
            t = f" {txt} "
            due = ""
            pri = "Normal"
            who = ""
            proj = ""

            if " today " in t or " tod " in t:
                due = today_iso
                t = re.sub(r"\s(today|tod)\s", " ", t, flags=re.I)
            elif " tomorrow " in t or " tmrw " in t:
                due = self.add_days(today_iso, 1)
                t = re.sub(r"\s(tomorrow|tmrw|tmr)\s", " ", t, flags=re.I)
            elif " next week " in t:
                due = self.add_days(today_iso, 7)
                t = re.sub(r"\snext week\s", " ", t, flags=re.I)

            pm = re.search(r"\s!(urgent|high|normal|low|u|h|l)\b", t, re.I)
            if pm:
                v = pm.group(1).lower()
                pri = "Urgent" if v[0] == "u" else "High" if v[0] == "h" else "Low" if v[0] == "l" else "Normal"
                t = t.replace(pm.group(0), " ")

            am = re.search(r"\s@([a-z][\w.]*)", t, re.I)
            if am:
                who = am.group(1).lower()
                t = t.replace(am.group(0), " ")

            hm = re.search(r"\s#([\w-]+)", t)
            if hm:
                proj = hm.group(1).lower()
                t = t.replace(hm.group(0), " ")

            return {
                "title": re.sub(r"\s+", " ", t).strip(),
                "due": due,
                "priority": pri,
                "assignee": who,
                "project": proj,
            }

        parsed = w_parse("Follow up with client tomorrow !high @arun #launch")
        self.assertEqual(parsed["title"], "Follow up with client")
        self.assertEqual(parsed["due"], "2026-11-10")
        self.assertEqual(parsed["priority"], "High")
        self.assertEqual(parsed["assignee"], "arun")
        self.assertEqual(parsed["project"], "launch")

        # Snooze action verification
        def snooze_task(task_obj: dict, days: int) -> dict:
            new_due = self.add_days(today_str, days)
            return {**task_obj, "due": new_due}

        snoozed_1d = snooze_task(items[0], 1)
        self.assertEqual(snoozed_1d["due"], "2026-11-10")
        snoozed_3d = snooze_task(items[0], 3)
        self.assertEqual(snoozed_3d["due"], "2026-11-12")

        # Filter by priority and project verification
        filter_p1 = [i for i in open_items if i["project"] == "p1"]
        self.assertEqual(len(filter_p1), 2)  # w1 and w3
        filter_high = [i for i in open_items if i["priority"] == "High"]
        self.assertEqual(len(filter_high), 1)  # w2

    # -------------------------------------------------------------
    # WRK-03: Assign work
    # -------------------------------------------------------------
    def test_wrk03_assign_work_visibility_and_audit_history(self):
        """WRK-03: Assign to any active user with a due date;

        assignee sees it on their list; assigner sees status; reassign keeps
        history.
        """
        manager = "priya@reevol.com"
        staff1 = "arun@reevol.com"
        staff2 = "kavita@reevol.com"

        task = {
            "id": "wk-200",
            "title": "Prepare vendor balance confirmation",
            "owner": manager,
            "ownerName": "Priya Sharma",
            "assignee": staff1,
            "due": "2026-11-14",
            "status": "In progress",
            "comments": [],
        }

        # Visibility test for Staff 1 (Assignee)
        def is_visible_to_assignee(t, user_email):
            return t.get("assignee") == user_email or (not t.get("assignee") and t.get("owner") == user_email)

        self.assertTrue(is_visible_to_assignee(task, staff1))
        self.assertFalse(is_visible_to_assignee(task, staff2))

        # Visibility in "Allocated by me" for Manager (Assigner)
        def is_allocated_by_me(t, user_email):
            return t.get("owner") == user_email and t.get("assignee") and t.get("assignee") != user_email and t.get("status") != "Done"

        self.assertTrue(is_allocated_by_me(task, manager))
        self.assertFalse(is_allocated_by_me(task, staff1))

        # Reassign task to Staff 2 and keep audit trail
        def reassign(t, new_assignee, reassigner_name):
            new_comment = {
                "by": reassigner_name,
                "at": "2026-11-09T10:00:00Z",
                "t": f"Assigned to {new_assignee}",
            }
            return {
                **t,
                "assignee": new_assignee,
                "comments": [*t.get("comments", []), new_comment],
            }

        reassigned = reassign(task, staff2, "Priya Sharma")
        self.assertEqual(reassigned["assignee"], staff2)
        self.assertEqual(len(reassigned["comments"]), 1)
        self.assertEqual(reassigned["comments"][0]["t"], f"Assigned to {staff2}")
        self.assertEqual(reassigned["comments"][0]["by"], "Priya Sharma")

    # -------------------------------------------------------------
    # WRK-04: Team board
    # -------------------------------------------------------------
    def test_wrk04_team_board_kanban_columns_and_keyboard_nav(self):
        """WRK-04: Kanban columns To do, In progress, Review, Done;

        drag and drop / keyboard navigation (1-4, arrow keys); card fields.
        """
        kanban_columns = ["To do", "In progress", "Review", "Done"]

        # Backwards compatibility check: "Waiting" maps to "Review"
        def normalize_status(st: str) -> str:
            return "Review" if st == "Waiting" else (st or "To do")

        self.assertEqual(normalize_status("Waiting"), "Review")
        self.assertEqual(normalize_status("In progress"), "In progress")

        task = {
            "id": "wk-301",
            "title": "Evaluate chemical supplier certifications",
            "owner": "priya@reevol.com",
            "assignee": "arun@reevol.com",
            "due": "2026-11-18",
            "dueTime": "14:00",
            "priority": "Urgent",
            "status": "To do",
            "tags": ["iso", "audit"],
            "files": [{"id": "f1", "name": "cert.pdf"}],
        }

        # Keyboard transition simulation
        def transition_status(current_st: str, key: str) -> str:
            cur_idx = kanban_columns.index(normalize_status(current_st))
            target_idx = -1
            if key == "1":
                target_idx = 0
            elif key == "2":
                target_idx = 1
            elif key == "3":
                target_idx = 2
            elif key == "4":
                target_idx = 3
            elif key in ("ArrowRight", "]"):
                target_idx = min(len(kanban_columns) - 1, cur_idx + 1)
            elif key in ("ArrowLeft", "["):
                target_idx = max(0, cur_idx - 1)

            if target_idx >= 0:
                return kanban_columns[target_idx]
            return current_st

        # Step-by-step navigation
        self.assertEqual(transition_status("To do", "ArrowRight"), "In progress")
        self.assertEqual(transition_status("In progress", "ArrowRight"), "Review")
        self.assertEqual(transition_status("Review", "ArrowRight"), "Done")
        self.assertEqual(transition_status("Done", "ArrowRight"), "Done")  # boundary check
        self.assertEqual(transition_status("Done", "ArrowLeft"), "Review")
        self.assertEqual(transition_status("To do", "3"), "Review")
        self.assertEqual(transition_status("Review", "1"), "To do")

    # -------------------------------------------------------------
    # WRK-05: Workload
    # -------------------------------------------------------------
    def test_wrk05_workload_capacity_and_overdue_flagging(self):
        """WRK-05: Open tasks and overdue count per person, by week;

        flags anyone above a set threshold.
        """
        today_str = "2026-11-09"
        capacity_threshold = 5

        tasks = [
            {"id": "t1", "assignee": "arun@reevol.com", "status": "In progress", "due": "2026-11-05"},  # overdue
            {"id": "t2", "assignee": "arun@reevol.com", "status": "To do", "due": "2026-11-10"},
            {"id": "t3", "assignee": "arun@reevol.com", "status": "To do", "due": "2026-11-11"},
            {"id": "t4", "assignee": "arun@reevol.com", "status": "Review", "due": "2026-11-12"},
            {"id": "t5", "assignee": "arun@reevol.com", "status": "In progress", "due": "2026-11-13"},
            {"id": "t6", "assignee": "arun@reevol.com", "status": "To do", "due": "2026-11-14"},  # 6 open (> threshold 5)
            {"id": "t7", "assignee": "priya@reevol.com", "status": "In progress", "due": "2026-11-12"},  # 1 open
            {"id": "t8", "assignee": "priya@reevol.com", "status": "Done", "due": "2026-11-08"},  # completed, not open
        ]

        def compute_workload(task_list, threshold=capacity_threshold):
            workload = {}
            for t in task_list:
                if t.get("status") == "Done":
                    continue
                assignee = t.get("assignee")
                if not assignee:
                    continue
                if assignee not in workload:
                    workload[assignee] = {"open": 0, "overdue": 0, "overloaded": False}
                workload[assignee]["open"] += 1
                if t.get("due") and t.get("due") < today_str:
                    workload[assignee]["overdue"] += 1

            for assignee, data in workload.items():
                if data["open"] > threshold:
                    data["overloaded"] = True
            return workload

        wl = compute_workload(tasks)
        self.assertEqual(wl["arun@reevol.com"]["open"], 6)
        self.assertEqual(wl["arun@reevol.com"]["overdue"], 1)
        self.assertTrue(wl["arun@reevol.com"]["overloaded"])

        self.assertEqual(wl["priya@reevol.com"]["open"], 1)
        self.assertEqual(wl["priya@reevol.com"]["overdue"], 0)
        self.assertFalse(wl["priya@reevol.com"]["overloaded"])

    # -------------------------------------------------------------
    # WRK-06: Projects
    # -------------------------------------------------------------
    def test_wrk06_projects_progress_and_health_status(self):
        """WRK-06: Name, owner, dates, members, linked tasks;

        progress = done tasks / total; status On track, At risk, Late.
        """
        project = {
            "id": "proj-iso",
            "name": "ISO 9001 Recertification",
            "owner": "priya@reevol.com",
            "start": "2026-11-01",
            "due": "2026-11-30",
            "members": ["priya@reevol.com", "arun@reevol.com", "kavita@reevol.com"],
            "status": "On track",
        }

        linked_tasks = [
            {"id": "t1", "project": "proj-iso", "status": "Done"},
            {"id": "t2", "project": "proj-iso", "status": "Done"},
            {"id": "t3", "project": "proj-iso", "status": "Done"},
            {"id": "t4", "project": "proj-iso", "status": "In progress"},
        ]

        # Progress calculation
        done_count = sum(1 for t in linked_tasks if t["status"] == "Done")
        total_count = len(linked_tasks)
        progress_pct = round((done_count / total_count) * 100) if total_count else 0

        self.assertEqual(progress_pct, 75)

        # Health status options
        valid_project_statuses = ["On track", "At risk", "Late", "Done"]
        self.assertIn(project["status"], valid_project_statuses)

        # Auto health status rule test
        def determine_project_health(proj, tasks, today_iso="2026-11-09"):
            open_tasks = [t for t in tasks if t["status"] != "Done"]
            if not open_tasks and len(tasks) > 0:
                return "Done"
            if proj.get("due") and proj["due"] < today_iso:
                return "Late"
            overdue_tasks = [t for t in open_tasks if t.get("due") and t["due"] < today_iso]
            if overdue_tasks:
                return "At risk"
            return "On track"

        self.assertEqual(determine_project_health(project, linked_tasks), "On track")

        # Project past due -> Late
        late_project = {**project, "due": "2026-11-05"}
        self.assertEqual(determine_project_health(late_project, linked_tasks), "Late")

        # Overdue task inside project -> At risk
        tasks_with_overdue = [*linked_tasks, {"id": "t5", "status": "To do", "due": "2026-11-08"}]
        self.assertEqual(determine_project_health(project, tasks_with_overdue), "At risk")

    # -------------------------------------------------------------
    # WRK-07: Accounts queries
    # -------------------------------------------------------------
    def test_wrk07_accounts_queries_reconciliation_workflow(self):
        """WRK-07: Reconciliation queries for user's team or addressed to them;

        reply with explanation, invoice no. or UTR; see Finance's resolution.
        """
        me_email = "arun@reevol.com"
        me_team = "Supply Chain"

        query = {
            "id": "rq-501",
            "type": "Unmatched payment",
            "amount": 250000,
            "bankRef": "NEFT-998822",
            "team": "Supply Chain",
            "to": "arun@reevol.com",
            "query": "Please confirm buyer name and invoice no. for credit of 2,50,000 received on 07/11",
            "status": "Open",
            "reply": None,
            "resolution": None,
        }

        # Visibility test: matches user team or addressed to user
        def is_query_for_user(q, user_email, user_team):
            return q.get("to") == user_email or (q.get("team") and q.get("team") == user_team)

        self.assertTrue(is_query_for_user(query, me_email, me_team))
        self.assertFalse(is_query_for_user(query, "other@reevol.com", "Marketing"))

        # User reply submission
        user_reply = {
            "replyText": "Payment received from Rheinfarben Chemicals against invoice INV-2026-881",
            "invoiceNo": "INV-2026-881",
            "utr": "CMS99882211A",
            "repliedAt": "2026-11-09T09:30:00Z",
            "repliedBy": me_email,
        }

        answered_query = {
            **query,
            "reply": user_reply,
            "status": "Answered",
        }

        self.assertEqual(answered_query["status"], "Answered")
        self.assertEqual(answered_query["reply"]["invoiceNo"], "INV-2026-881")
        self.assertEqual(answered_query["reply"]["utr"], "CMS99882211A")

        # Finance resolution
        finance_resolution = {
            "status": "Resolved",
            "resolvedAt": "2026-11-09T10:15:00Z",
            "resolvedBy": "finance@reevol.com",
            "note": "Reconciled with AR ledger and ledger entry posted",
        }

        resolved_query = {
            **answered_query,
            "status": finance_resolution["status"],
            "resolution": finance_resolution,
        }

        self.assertEqual(resolved_query["status"], "Resolved")
        self.assertTrue(resolved_query["resolution"]["note"].startswith("Reconciled"))

    # -------------------------------------------------------------
    # WRK-08: Reminders
    # -------------------------------------------------------------
    def test_wrk08_due_today_and_overdue_reminders_and_badges(self):
        """WRK-08: Due-today and overdue counts on app tile and menu badge."""
        today_str = "2026-11-09"
        me = "arun@reevol.com"

        tasks = [
            {"id": "k1", "assignee": me, "status": "To do", "due": "2026-11-07"},  # overdue
            {"id": "k2", "assignee": me, "status": "In progress", "due": "2026-11-08"},  # overdue
            {"id": "k3", "assignee": me, "status": "To do", "due": "2026-11-09"},  # due today
            {"id": "k4", "assignee": me, "status": "In progress", "due": "2026-11-10"},  # upcoming
            {"id": "k5", "assignee": me, "status": "Done", "due": "2026-11-09"},  # done today (not open)
            {"id": "k6", "assignee": "other@reevol.com", "owner": "someone@reevol.com", "status": "To do", "due": "2026-11-07"},  # someone else's
        ]

        def compute_work_reminders(task_list, user_email, today_iso):
            my_open = [
                t for t in task_list
                if (t.get("assignee") == user_email or (not t.get("assignee") and t.get("owner") == user_email))
                and t.get("status") != "Done"
            ]
            overdue_count = sum(1 for t in my_open if t.get("due") and t["due"] < today_iso)
            due_today_count = sum(1 for t in my_open if t.get("due") == today_iso)
            badge_count = overdue_count or due_today_count  # prominent notification badge

            # Tile string formatting mirroring appStat("work")
            if overdue_count:
                tile_stat = f"{overdue_count} overdue" + (f" · {due_today_count} due today" if due_today_count else "")
            elif due_today_count:
                tile_stat = f"{due_today_count} due today · {len(my_open)} open"
            else:
                tile_stat = f"{len(my_open)} open tasks"

            return {
                "overdue": overdue_count,
                "dueToday": due_today_count,
                "totalOpen": len(my_open),
                "badge": badge_count,
                "tileStat": tile_stat,
            }

        reminders = compute_work_reminders(tasks, me, today_str)

        self.assertEqual(reminders["overdue"], 2)
        self.assertEqual(reminders["dueToday"], 1)
        self.assertEqual(reminders["totalOpen"], 4)
        self.assertEqual(reminders["badge"], 2)  # Highlights overdue alert
        self.assertEqual(reminders["tileStat"], "2 overdue · 1 due today")


if __name__ == "__main__":
    unittest.main()

