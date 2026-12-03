"""Database retrieval engine for Ask One Radar AI Assistant.

Performs intelligent multi-module retrieval from PostgreSQL (app_records & comtrade_trades)
so Ask One Radar can accurately answer any question about any module or submodule.
"""

import json
import re
from typing import Any

from core import db

# Module to collections mapping
MODULE_COLLECTIONS: dict[str, list[str]] = {
    # HRMS & Workforce
    "employees": ["employees", "orgunits", "roles"],
    "leaves": ["leaves", "employees", "hrsettings"],
    "attendance": ["attendance", "attendance_regs", "devices", "employees"],
    "payroll": ["payslips", "payruns", "employees"],
    "recruitment": ["candidates", "jobs"],
    "claims": ["claims", "employees"],
    "reviews": ["reviews", "employees"],
    # Work & Tasks
    "tasks": ["tasks", "work", "projects", "employees"],
    "projects": ["projects", "tasks", "work", "employees"],
    "work": ["work", "tasks", "projects"],
    # Visitors & Front Desk
    "visits": ["visits", "devices", "vsettings", "employees"],
    # Commercial / Trade Desk
    "orders": ["orders", "buyers", "products", "plants"],
    "buyers": ["buyers", "accounts"],
    "plants": ["plants", "facilities"],
    "products": ["products", "plants", "costings", "rmprices"],
    # Invoicing & Accounting
    "invoices": ["invoices", "buyers", "accounts"],
    "ledger": ["ledger", "journals", "coa", "accounts"],
    "accounts": ["accounts", "bankstmt", "facilities"],
    "reconciliation": ["reconday", "reconm", "reconq", "bankstmt"],
    # Risk & Treasury
    "compliance": ["compliance"],
    "approvals": ["approvals", "payreq", "treds"],
    "hedging": ["forwards", "hedgeset", "facilities"],
    "risk": ["riskreg", "cpfiles", "buyers"],
    # CRM
    "crm": ["leads", "accounts", "contacts", "tasks"],
    # Chemistry & Labs
    "chemlib": ["chemlib", "products", "rmprices", "costings"],
    "lab": ["experiments", "samples", "chemlib"],
    "pricing": ["rmprices", "pricelog", "markets"],
    # Market Radar & Trade
    "intel": ["intel", "news", "watchlist"],
    "settings": ["settings", "users", "roles", "orgunits"],
}

# Keyword aliases mapping to module keys
KEYWORD_MODULE_MAP: dict[str, str] = {
    # HR
    "employee": "employees", "employees": "employees", "staff": "employees", "team": "employees",
    "worker": "employees", "headcount": "employees", "department": "employees", "orgunit": "employees",
    "leave": "leaves", "leaves": "leaves", "vacation": "leaves", "holiday": "leaves", "cl": "leaves", "sl": "leaves", "pl": "leaves",
    "attendance": "attendance", "punch": "attendance", "punches": "attendance", "clock": "attendance",
    "present": "attendance", "absent": "attendance", "late": "attendance", "shift": "attendance", "biometric": "attendance",
    "regularization": "attendance", "regularise": "attendance",
    "payslip": "payroll", "payslips": "payroll", "payroll": "payroll", "salary": "payroll", "ctc": "payroll",
    "bonus": "payroll", "pf": "payroll", "esic": "payroll", "tds": "payroll",
    "candidate": "recruitment", "candidates": "recruitment", "job": "recruitment", "jobs": "recruitment",
    "interview": "recruitment", "resume": "recruitment", "hiring": "recruitment",
    "claim": "claims", "claims": "claims", "reimbursement": "claims", "expense": "claims",
    "review": "reviews", "reviews": "reviews", "appraisal": "reviews", "performance": "reviews",
    # Work & Tasks
    "task": "tasks", "tasks": "tasks", "todo": "tasks", "todos": "tasks", "deadline": "tasks", "assignment": "tasks",
    "project": "projects", "projects": "projects", "deliverable": "projects", "milestone": "projects",
    "workboard": "work", "workload": "work", "kanban": "work",
    # Visitors
    "visitor": "visits", "visitors": "visits", "guest": "visits", "visit": "visits", "visits": "visits",
    "badge": "visits", "badges": "visits", "front desk": "visits", "gatepass": "visits", "on site": "visits",
    # Orders & Trade
    "order": "orders", "orders": "orders", "shipment": "orders", "shipments": "orders", "container": "orders",
    "contract": "orders", "proforma": "orders", "bl": "orders",
    "buyer": "buyers", "buyers": "buyers", "customer": "buyers", "customers": "buyers", "ecgc": "buyers",
    "plant": "plants", "plants": "plants", "factory": "plants", "supplier": "plants", "suppliers": "plants", "vendor": "plants",
    "product": "products", "products": "products", "catalog": "products", "grade": "products",
    # Invoicing & Accounting
    "invoice": "invoices", "invoices": "invoices", "bill": "invoices", "bills": "invoices", "receivable": "invoices", "receivables": "invoices",
    "ledger": "ledger", "journal": "ledger", "journals": "ledger", "coa": "ledger", "chart of accounts": "ledger",
    "trial balance": "ledger", "balance sheet": "ledger", "p&l": "ledger",
    "bank": "accounts", "cash": "accounts", "bank account": "accounts", "statement": "accounts", "bankstmt": "accounts",
    "reconciliation": "reconciliation", "recon": "reconciliation", "brs": "reconciliation", "match": "reconciliation", "mismatch": "reconciliation",
    # Risk & Treasury
    "compliance": "compliance", "statutory": "compliance", "gst": "compliance", "filing": "compliance",
    "approval": "approvals", "approvals": "approvals", "payreq": "approvals", "treds": "approvals", "discounting": "approvals",
    "hedge": "hedging", "hedging": "hedging", "forward": "hedging", "forwards": "hedging", "exposure": "hedging", "fx": "hedging",
    "risk": "risk", "cpfile": "risk", "cpfiles": "risk",
    # CRM
    "crm": "crm", "lead": "crm", "leads": "crm", "deal": "crm", "deals": "crm", "pipeline": "crm", "contact": "crm", "contacts": "crm",
    # Chemistry
    "chemical": "chemlib", "chemicals": "chemlib", "chemlib": "chemlib", "cas": "chemlib", "formula": "chemlib",
    "pgmea": "chemlib", "tio2": "chemlib", "hazard": "chemlib", "ghs": "chemlib",
    "costing": "chemlib", "costings": "chemlib", "cost sheet": "chemlib",
    "experiment": "lab", "experiments": "lab", "sample": "lab", "samples": "lab",
    "raw material": "pricing", "rm price": "pricing", "rm prices": "pricing", "rmprices": "pricing",
    "methanol": "pricing", "acetic acid": "pricing", "acetone": "pricing", "phenol": "pricing",
    # Market & Settings
    "intel": "intel", "competitor": "intel", "market": "intel", "watchlist": "intel", "news": "intel",
    "setting": "settings", "settings": "settings", "user": "settings", "users": "settings", "role": "settings", "roles": "settings"
}

DEPT_NAME_MAP: dict[str, str] = {
    "ou_ops": "Operations",
    "ou_rd": "R&D",
    "ou_qa": "Quality Assurance",
    "ou_sales": "Sales & Trading",
    "dept_tech": "Technology & Engineering",
    "ou_chem": "Specialty Chemicals",
}

STOP_WORDS = {
    "what", "is", "the", "are", "of", "and", "in", "to", "for", "from", "any", "a", "an", "do",
    "we", "have", "can", "you", "tell", "me", "show", "give", "which", "who", "where", "when",
    "how", "list", "all", "please", "about", "status", "data", "database", "moduloes", "submoduues",
    "module", "submodule", "questions", "question", "response", "our", "my", "system", "one", "radar",
    "get", "find", "view", "check", "with", "that", "this", "there", "some",
    "their", "them", "they", "email", "emails", "mail", "id", "ids", "code", "codes",
    "name", "names", "detail", "details", "info", "information", "each", "every",
    "number", "numbers", "employee", "employees", "staff", "record", "records"
}


def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v) if v is not None and v != "" else default
    except (ValueError, TypeError):
        return default


def clean_record(data: dict[str, Any], collection: str, is_admin_or_hr: bool = False) -> dict[str, Any]:
    """Clean and redact sensitive info according to role permissions."""
    item = dict(data)
    # Never expose credentials
    for k in ("password", "password_hash", "hash", "salt", "plainPassword", "api_key", "apiKey", "secret_key"):
        item.pop(k, None)
    # Mask salary and banking for non-HR/Admin if employee
    if collection == "employees" and not is_admin_or_hr:
        item.pop("ctcAnnual", None)
        item.pop("bonusAnnual", None)
        item.pop("acct", None)
        item.pop("ifsc", None)
        item.pop("bankName", None)
        item.pop("uan", None)
        item.pop("esicNo", None)
    # Mask PAN/Aadhaar
    if "aadhaar" in item:
        item["aadhaar"] = "••••" + str(item["aadhaar"])[-4:]
    if "aadhaar4" in item and not is_admin_or_hr:
        item["aadhaar4"] = "••••"
    return item


def format_record_compact(collection: str, rec_id: str, data: dict[str, Any]) -> str:
    """Format single database record into concise, readable markdown line."""
    if collection == "employees":
        code = data.get("code") or data.get("empCode") or data.get("employeeId") or rec_id
        email = data.get("email") or "-"
        name = data.get("name") or rec_id
        desig = data.get("designation") or "-"
        dept_raw = data.get("departmentId") or data.get("department") or ""
        dept_name = DEPT_NAME_MAP.get(dept_raw, dept_raw) if dept_raw else "-"
        phone = data.get("phone") or "-"
        mode = data.get("workMode") or "Active"
        doj = data.get("doj") or "-"
        return (
            f"- Employee: **{name}** | Employee ID: `{code}` | Email: `{email}` | "
            f"Designation: {desig} | Department: {dept_name} | Phone: {phone} | "
            f"Status: {mode} | Joined: {doj} (Record ID: #{rec_id})"
        )
    if collection == "leaves":
        emp = data.get("empName") or data.get("empId") or "-"
        return f"- Leave #{rec_id} | Employee: **{emp}** | Type: {data.get('type')} ({data.get('days')} days, {data.get('from')} to {data.get('to')}) | Status: **{data.get('status')}** | Reason: {data.get('reason', '-')}"
    if collection == "attendance":
        emp = data.get("empName") or data.get("empId") or "-"
        return f"- Attendance {data.get('date')} | Employee: **{emp}** | In: {data.get('in', '-')} Out: {data.get('out', '-')} | Status: {data.get('s', '-')} ({data.get('by', '-')})"
    if collection == "attendance_regs":
        emp = data.get("empName") or data.get("empId") or "-"
        return f"- Regularization #{rec_id} | Employee: **{emp}** | Date: {data.get('date')} | Status: {data.get('status')} | Reason: {data.get('reason', '-')}"
    if collection == "tasks":
        return f"- Task #{rec_id}: **{data.get('title')}** | Owner: {data.get('owner', '-')} | Priority: {data.get('priority', '-')} | Status: **{data.get('status', '-')}** | Due: {data.get('due', '-')}"
    if collection == "projects":
        return f"- Project: **{data.get('name')}** | Owner: {data.get('owner', '-')} | Status: {data.get('status', '-')} | Due: {data.get('due', '-')} | Desc: {data.get('desc', '-')}"
    if collection == "work":
        return f"- Work Item: **{data.get('title')}** | Assignee: {data.get('assignee', '-')} | Stage: {data.get('stage', '-')} | Due: {data.get('due', '-')}"
    if collection == "visits":
        host = data.get("hostName") or data.get("hostId") or "-"
        return f"- Visitor: **{data.get('name')}** ({data.get('company', '-')}) | Host: {host} | Status: **{data.get('status', '-')}** | Badge: {data.get('badgeNo', '-')} | Checked-in: {data.get('checkIn', '-')} | Phone: {data.get('phone', '-')}"
    if collection == "orders":
        q = data.get("quote", {})
        c = data.get("contract", {})
        return f"- Order **{data.get('no', rec_id)}** | Buyer: {data.get('buyerId', '-')} | Product: {data.get('productId', '-')} | Price: ${q.get('price', '-')} / {c.get('qty', '-')}t | Term: {c.get('term', '-')} | Port: {c.get('pod', '-')}"
    if collection == "invoices":
        lines = data.get("lines", [])
        tot = 0.0
        if isinstance(lines, list):
            for l in lines:
                if isinstance(l, dict):
                    try:
                        tot += float(l.get("qty") or 0) * float(l.get("rate") or 0)
                    except (ValueError, TypeError):
                        pass
        return f"- Invoice **{data.get('no', rec_id)}** | Date: {data.get('date', '-')} | Port: {data.get('pod', '-')} | Lines: {len(lines) if isinstance(lines, list) else 0} items | Est Value: ${tot:,.2f}"
    if collection == "buyers":
        ecgc = _safe_float(data.get("ecgcLimit"))
        return f"- Buyer: **{data.get('name')}** | Country: {data.get('country', '-')} | Score: {data.get('score', '-')} | ECGC Limit: ${ecgc:,.0f} | Allowed Term: {data.get('allowedTerm', '-')}"
    if collection == "plants":
        return f"- Plant/Supplier: **{data.get('name')}** | Cluster: {data.get('cluster', '-')} | GSTIN: {data.get('gstin', '-')} | Credit Days: {data.get('creditDays', '-')} | Util: {data.get('utilisation', '-')}"
    if collection == "products":
        return f"- Product: **{data.get('name')}** | Grade: {data.get('grade', '-')} | HS: {data.get('hs', '-')} | Plant Price: ₹{data.get('exwKg', '-')}/kg"
    if collection == "chemlib":
        ghs = ", ".join(data.get("ghs", [])) if isinstance(data.get("ghs"), list) else ""
        return f"- Chemical: **{data.get('name')}** | CAS: {data.get('cas', '-')} | UN: {data.get('un', '-')} | HS6: {data.get('hs6', '-')} | BP: {data.get('bp', '-')}°C | GHS: {ghs} | Uses: {data.get('uses', '-')}"
    if collection == "rmprices":
        pts = data.get("points", [])
        last_val = pts[-1]["v"] if pts and isinstance(pts, list) and isinstance(pts[-1], dict) else "-"
        return f"- RM Price: **{data.get('name')}** ({data.get('region', '-')}) | Latest: {last_val} {data.get('unit', '')} | Note: {data.get('note', '-')}"
    if collection == "accounts":
        op = _safe_float(data.get("opening"))
        return f"- Account: **{data.get('name')}** ({data.get('bank', '-')}) | Type: {data.get('type', '-')} | Acct No: ...{data.get('number', '-')} | Opening: ₹{op:,.0f}"
    if collection == "approvals":
        return f"- Approval: **{data.get('title', rec_id)}** | Type: {data.get('type', '-')} | Context: {data.get('ctx', '-')}"
    if collection == "compliance":
        return f"- Compliance Item: **{data.get('item', rec_id)}** ({data.get('type', '-')}) | Period: {data.get('period', '-')} | Due: {data.get('due', '-')} | Status: **{data.get('status', '-')}** | Owner: {data.get('owner', '-')}"
    if collection == "candidates":
        return f"- Candidate: **{data.get('name')}** | Job: {data.get('jobId', '-')} | Stage: **{data.get('stage', '-')}** | Phone: {data.get('phone', '-')} | Notes: {data.get('notes', '-')}"
    if collection == "jobs":
        return f"- Job Opening: **{data.get('title')}** | Dept: {data.get('department', '-')} | Status: {data.get('status', '-')} | Openings: {data.get('openings', 1)}"
    if collection == "claims":
        amt = _safe_float(data.get("amount"))
        return f"- Claim #{rec_id}: ₹{amt:,.0f} | Emp: {data.get('empId', '-')} | Status: **{data.get('status', '-')}** | Desc: {data.get('desc', '-')} | Date: {data.get('date', '-')}"
    if collection == "leads":
        val = _safe_float(data.get("value"))
        return f"- Lead/Deal: **{data.get('company', rec_id)}** | Owner: {data.get('owner', '-')} | Prob: {data.get('prob', '-')}% | Value: ${val:,.0f} | Notes: {data.get('notes', '-')}"
    if collection == "contacts":
        return f"- Contact: **{data.get('name')}** | Company: {data.get('company', '-')} | Email: {data.get('email', '-')} | Phone: {data.get('phone', '-')}"
    if collection == "forwards":
        amt_usd = _safe_float(data.get("amountUsd"))
        return f"- FX Forward: **{data.get('ref', rec_id)}** | Amount: ${amt_usd:,.0f} | Rate: ₹{data.get('rate', '-')} | Maturity: {data.get('maturity', '-')}"
    if collection == "reconq":
        amt = _safe_float(data.get("amt"))
        return f"- Recon Query #{data.get('no', rec_id)}: ₹{amt:,.0f} | Kind: {data.get('kind', '-')} | Team: {data.get('team', '-')} | Due: {data.get('due', '-')}"
    if collection == "payslips":
        return f"- Payslip: **{data.get('filename', rec_id)}** | Period: {data.get('pay_period', '-')} | Dept: {data.get('department', '-')} | Status: {data.get('status', '-')}"

    # Generic fallback
    summary_fields = []
    for k in ("name", "title", "status", "type", "date", "due", "amount", "total", "code", "no"):
        if k in data and data[k]:
            summary_fields.append(f"{k}: {data[k]}")
    details = ", ".join(summary_fields) if summary_fields else str(list(data.keys())[:6])
    return f"- [{collection}] #{rec_id}: {details}"


def retrieve_database_context(user_query: str, user: dict[str, Any] | None = None) -> str:
    """Intelligently query PostgreSQL for relevant records matching user's question across all modules."""
    user_role = (user or {}).get("role", "User")
    is_admin_or_hr = user_role in {"Admin", "HR"}

    q_lower = user_query.lower()

    # 1. Determine target collections based on module & keyword intent
    target_collections: set[str] = set()
    for kw, mod_key in KEYWORD_MODULE_MAP.items():
        if re.search(r"\b" + re.escape(kw) + r"\b", q_lower):
            target_collections.update(MODULE_COLLECTIONS.get(mod_key, []))

    # Extract search tokens for direct SQL text matching
    raw_tokens = [w for w in re.findall(r"[a-zA-Z0-9_-]{3,}", q_lower) if w not in STOP_WORDS]

    # Check if this is a general/overview question
    is_overview = any(w in q_lower for w in ("overview", "all module", "all modules", "summary", "everything", "database", "stats", "status", "pulse", "what do we have"))

    lines: list[str] = []

    with db.connect() as conn:
        with conn.cursor() as cur:
            # 2. Query Live Module Counts & Pulse
            cur.execute("SELECT collection, count(*) as cnt FROM app_records GROUP BY collection ORDER BY cnt DESC;")
            all_counts = {r["collection"]: r["cnt"] for r in cur.fetchall()}

            # High-level summary line
            top_modules_summary = ", ".join([f"{c}: {n}" for c, n in list(all_counts.items())[:12]])
            lines.append("### SYSTEM PULSE & LIVE DATABASE COUNTS")
            lines.append(f"Total Collections in DB: {len(all_counts)} | Top: {top_modules_summary}")

            # Build global employee resolution map upfront for all entity references
            cur.execute("SELECT id, data FROM app_records WHERE collection = 'employees';")
            emp_map: dict[str, dict[str, Any]] = {}
            for er in cur.fetchall():
                ed = er["data"]
                emp_map[er["id"]] = {
                    "name": ed.get("name", er["id"]),
                    "code": ed.get("code") or ed.get("empCode") or ed.get("employeeId") or er["id"],
                    "email": ed.get("email", ""),
                }

            def _enrich_employee_refs(d: dict[str, Any]) -> dict[str, Any]:
                item = dict(d)
                if "empId" in item and item["empId"] in emp_map:
                    info = emp_map[item["empId"]]
                    item["empName"] = f"{info['name']} (ID: {info['code']})"
                if "hostId" in item and item["hostId"] in emp_map:
                    info = emp_map[item["hostId"]]
                    item["hostName"] = f"{info['name']} (ID: {info['code']})"
                if "owner" in item and item["owner"] in emp_map:
                    info = emp_map[item["owner"]]
                    item["owner"] = f"{info['name']} (ID: {info['code']})"
                return item

            # 3. If target collections identified, fetch records from them FIRST
            matched_records_count = 0
            if target_collections:
                lines.append("\n### MATCHED MODULE DATA FROM DATABASE")
                # Put primary collection first
                sorted_cols = sorted(target_collections, key=lambda c: (0 if c == "employees" else (1 if c in ("orders", "invoices", "leaves", "tasks") else 2), c))

                for col in sorted_cols:
                    order_clause = "data->>'code' ASC" if col == "employees" else "updated_at DESC"
                    limit_cnt = 30 if col == "employees" else 20
                    cur.execute(
                        f"SELECT id, data FROM app_records WHERE collection = %s ORDER BY {order_clause} LIMIT {limit_cnt};",
                        (col,)
                    )
                    rows = cur.fetchall()
                    if rows:
                        lines.append(f"\n#### Collection: {col.upper()} ({len(rows)} records shown of {all_counts.get(col, len(rows))})")
                        for r in rows:
                            enriched = _enrich_employee_refs(r["data"])
                            cleaned = clean_record(enriched, col, is_admin_or_hr)
                            lines.append(format_record_compact(col, r["id"], cleaned))
                            matched_records_count += 1

            # 4. Fetch Actionable Items Snapshot (included for general queries or when relevant)
            if not target_collections or is_overview or any(c in target_collections for c in ("leaves", "attendance", "tasks", "visits", "approvals")):
                cur.execute("""
                    SELECT collection, id, data FROM app_records 
                    WHERE (collection = 'leaves' AND data->>'status' = 'Pending')
                       OR (collection = 'visits' AND data->>'status' = 'On site')
                       OR (collection = 'tasks' AND data->>'status' = 'Open')
                       OR (collection = 'approvals' AND data->>'status' = 'Pending')
                    LIMIT 12;
                """)
                actionable_rows = cur.fetchall()
                if actionable_rows:
                    lines.append("\n### CURRENT ACTIVE & ACTIONABLE ITEMS")
                    for r in actionable_rows:
                        enriched = _enrich_employee_refs(r["data"])
                        cleaned = clean_record(enriched, r["collection"], is_admin_or_hr)
                        lines.append(format_record_compact(r["collection"], r["id"], cleaned))

            # 5. Targeted Primary Entity Search (Employees, Buyers, Plants, Products, Leads, Orders, Invoices)
            named_tokens = [t for t in raw_tokens if t not in target_collections and t not in STOP_WORDS and len(t) >= 3]
            primary_entity_rows: list[dict[str, Any]] = []
            if named_tokens:
                token_patterns = [f"%{t}%" for t in named_tokens[:4]]
                # A. Direct employee match (by name, code, email, id)
                cur.execute("""
                    SELECT collection, id, data FROM app_records 
                    WHERE collection = 'employees' 
                      AND (data->>'name' ILIKE ANY(%s) 
                           OR data->>'code' ILIKE ANY(%s) 
                           OR data->>'email' ILIKE ANY(%s)
                           OR id ILIKE ANY(%s));
                """, (token_patterns, token_patterns, token_patterns, token_patterns))
                primary_entity_rows.extend(cur.fetchall())

                # B. Direct buyer match
                cur.execute("""
                    SELECT collection, id, data FROM app_records 
                    WHERE collection = 'buyers' 
                      AND (data->>'name' ILIKE ANY(%s) OR id ILIKE ANY(%s));
                """, (token_patterns, token_patterns))
                primary_entity_rows.extend(cur.fetchall())

                # C. Direct plant / supplier match
                cur.execute("""
                    SELECT collection, id, data FROM app_records 
                    WHERE collection = 'plants' 
                      AND (data->>'name' ILIKE ANY(%s) OR id ILIKE ANY(%s));
                """, (token_patterns, token_patterns))
                primary_entity_rows.extend(cur.fetchall())

                # D. Direct product / chemlib match
                cur.execute("""
                    SELECT collection, id, data FROM app_records 
                    WHERE collection IN ('products', 'chemlib') 
                      AND (data->>'name' ILIKE ANY(%s) OR data->>'grade' ILIKE ANY(%s) OR id ILIKE ANY(%s));
                """, (token_patterns, token_patterns, token_patterns))
                primary_entity_rows.extend(cur.fetchall())

                # E. Direct order / invoice match (by number)
                cur.execute("""
                    SELECT collection, id, data FROM app_records 
                    WHERE collection IN ('orders', 'invoices') 
                      AND (data->>'no' ILIKE ANY(%s) OR id ILIKE ANY(%s));
                """, (token_patterns, token_patterns))
                primary_entity_rows.extend(cur.fetchall())

                if primary_entity_rows:
                    lines.append(f"\n### DIRECT MATCHED ENTITY RECORDS FROM DATABASE (Matching '{', '.join(named_tokens[:4])}')")
                    seen_ids = set()
                    for r in primary_entity_rows:
                        if r["id"] in seen_ids:
                            continue
                        seen_ids.add(r["id"])
                        enriched = _enrich_employee_refs(r["data"])
                        cleaned = clean_record(enriched, r["collection"], is_admin_or_hr)
                        lines.append(format_record_compact(r["collection"], r["id"], cleaned))
                        matched_records_count += 1

            # 6. Broad secondary search for related activity (tasks, visits, leads, approvals)
            if named_tokens and matched_records_count < 25:
                search_terms = named_tokens[:3]
                conditions = " OR ".join(["data::text ILIKE %s" for _ in search_terms])
                params = [f"%{term}%" for term in search_terms]
                exclude_clause = "AND collection != 'bankstmt'" if not any(b in q_lower for b in ("bank", "stmt", "statement")) else ""
                cur.execute(
                    f"SELECT collection, id, data FROM app_records WHERE ({conditions}) {exclude_clause} LIMIT 15;",
                    tuple(params)
                )
                search_rows = cur.fetchall()
                seen_primary_ids = {p["id"] for p in primary_entity_rows}
                new_search_rows = [r for r in search_rows if r["collection"] not in target_collections and r["id"] not in seen_primary_ids]
                if new_search_rows:
                    lines.append(f"\n### RELATED ACTIVITY & CROSS-MODULE RECORDS")
                    for r in new_search_rows:
                        enriched = _enrich_employee_refs(r["data"])
                        cleaned = clean_record(enriched, r["collection"], is_admin_or_hr)
                        lines.append(format_record_compact(r["collection"], r["id"], cleaned))

            # 6. UN Comtrade trade data if trade / customs / pricing queried
            if any(w in q_lower for w in ("trade", "comtrade", "china", "customs", "export", "import", "hs code", "tariff")):
                cur.execute("""
                    SELECT cmd_code, cmd_desc, reporter_name, partner_name, flow_desc, period, trade_value_usd, qty, qty_unit
                    FROM comtrade_trades
                    ORDER BY id DESC LIMIT 10;
                """)
                trade_rows = cur.fetchall()
                if trade_rows:
                    lines.append("\n### UN COMTRADE TRADE INTELLIGENCE RECORDS")
                    for tr in trade_rows:
                        val = float(tr.get("trade_value_usd") or 0)
                        qty = float(tr.get("qty") or 0)
                        unit_val = (val / qty * 1000) if qty > 0 else 0
                        lines.append(f"- HS {tr.get('cmd_code')}: {tr.get('cmd_desc')} | {tr.get('flow_desc')} from {tr.get('reporter_name')} to {tr.get('partner_name', 'World')} | Period: {tr.get('period')} | Value: ${val:,.0f} | Qty: {qty:,.0f} {tr.get('qty_unit')} | Unit Value: ${unit_val:,.1f}/MT")

            # 7. If overview requested or no collections matched, give full module directory
            if is_overview or (not target_collections and matched_records_count == 0):
                lines.append("\n### COMPLETE DIRECTORY OF MODULES & RECORD COUNTS")
                for c, count in all_counts.items():
                    lines.append(f"- **{c}**: {count} records")

    return "\n".join(lines)
