"""Database access: a pooled connection factory plus schema initialisation.

Routers import this module and call ``db.connect()`` through the module
reference so tests can swap the database double with a single
``monkeypatch.setattr(db, "connect", ...)``.
"""

import time

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from psycopg_pool.errors import PoolTimeout

import config

_pool: ConnectionPool | None = None


def open_pool() -> ConnectionPool:
    """Create the process-wide connection pool (called once at startup)."""
    global _pool
    _pool = ConnectionPool(
        config.DATABASE_URL,
        kwargs={"row_factory": dict_row},
        min_size=1,
        max_size=8,
        open=True,
        name="one-radar-api",
    )
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def connect() -> psycopg.Connection:
    """Check out a pooled connection (or a direct one when no pool exists)."""
    if _pool is not None:
        return _pool.connection()
    return psycopg.connect(config.DATABASE_URL, row_factory=dict_row)


SCHEMA_SQL = (
    """CREATE TABLE IF NOT EXISTS app_records (
        collection text NOT NULL,
        id text NOT NULL,
        data jsonb NOT NULL,
        updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (collection, id)
    )""",
    """CREATE TABLE IF NOT EXISTS app_meta (
        key text PRIMARY KEY,
        created_at timestamptz NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS app_sessions (
        token_hash text PRIMARY KEY,
        user_id text NOT NULL,
        expires_at timestamptz NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS app_files (
        id text PRIMARY KEY,
        filename text NOT NULL,
        content_type text NOT NULL,
        size_bytes integer NOT NULL,
        owner_id text,
        data bytea NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    )""",
    # UN Comtrade trade statistics (Market Radar → Price vs China). A dedicated
    # relational table rather than app_records documents: these rows need real
    # indexes on commodity/reporter/partner/period, numeric aggregation for unit
    # values, and a natural-key unique constraint so re-syncs upsert instead of
    # duplicating. app_records is untouched.
    """CREATE TABLE IF NOT EXISTS comtrade_trades (
        id text PRIMARY KEY,
        source text NOT NULL DEFAULT 'UN Comtrade',
        source_url text,
        dataset_code text,
        classification_code text NOT NULL DEFAULT 'HS',
        cmd_code text NOT NULL,
        cmd_desc text,
        reporter_code text NOT NULL,
        reporter_name text,
        partner_code text NOT NULL DEFAULT '0',
        partner_name text,
        flow_code text NOT NULL,
        flow_desc text,
        freq_code text NOT NULL DEFAULT 'A',
        period text NOT NULL,
        ref_year integer,
        ref_month integer,
        trade_value_usd numeric,
        qty numeric,
        qty_unit_code text,
        qty_unit text,
        net_wgt_kg numeric,
        cif_value_usd numeric,
        fob_value_usd numeric,
        currency text NOT NULL DEFAULT 'USD',
        unit_value_usd_per_t numeric,
        unit_value_basis text,
        is_aggregate boolean,
        fetched_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT comtrade_trades_natural_key UNIQUE
            (classification_code, cmd_code, reporter_code, partner_code, flow_code, period)
    )""",
    """CREATE INDEX IF NOT EXISTS comtrade_trades_cmd_idx ON comtrade_trades (cmd_code)""",
    """CREATE INDEX IF NOT EXISTS comtrade_trades_reporter_idx ON comtrade_trades (reporter_code)""",
    """CREATE INDEX IF NOT EXISTS comtrade_trades_partner_idx ON comtrade_trades (partner_code)""",
    """CREATE INDEX IF NOT EXISTS comtrade_trades_period_idx ON comtrade_trades (period)""",
    """CREATE INDEX IF NOT EXISTS comtrade_trades_flow_idx ON comtrade_trades (flow_code)""",
    """CREATE INDEX IF NOT EXISTS comtrade_trades_reporter_partner_period_idx
        ON comtrade_trades (reporter_code, partner_code, period)""",
    # Per-slice sync bookkeeping: one row per (reporter, partner, flow, freq)
    # slice describing when it was last fetched and from which key, so the UI
    # can show freshness and repeated syncs can be skipped while fresh.
    """CREATE TABLE IF NOT EXISTS comtrade_sync_state (
        slice_key text PRIMARY KEY,
        reporter_code text NOT NULL,
        partner_code text NOT NULL,
        flow_code text NOT NULL,
        freq_code text NOT NULL DEFAULT 'A',
        classification_code text NOT NULL DEFAULT 'HS',
        last_period text,
        last_synced_at timestamptz,
        last_synced_by text,
        record_count integer NOT NULL DEFAULT 0,
        last_error text
    )""",
    # Official UN Comtrade reporter reference (M49 code, name, ISO codes),
    # downloaded from the public Reporters.json file and cached here so the
    # country selector never relies on a hardcoded list and keeps working
    # offline after the first successful refresh.
    """CREATE TABLE IF NOT EXISTS comtrade_reference_countries (
        code text PRIMARY KEY,
        name text NOT NULL,
        iso2 text,
        iso3 text,
        is_group integer NOT NULL DEFAULT 0,
        fetched_at timestamptz NOT NULL DEFAULT now()
    )""",
    # Audit trail: every mutating (non-GET) request is recorded here so a
    # breach or a mistake is traceable to a user and a moment. Written by the
    # audit middleware in core/audit.py, never by routers.
    """CREATE TABLE IF NOT EXISTS app_audit_log (
        id bigserial PRIMARY KEY,
        at timestamptz NOT NULL DEFAULT now(),
        user_id text,
        user_role text,
        method text NOT NULL,
        path text NOT NULL,
        status_code integer NOT NULL,
        ip text,
        user_agent text,
        detail text
    )""",
    """CREATE INDEX IF NOT EXISTS app_audit_log_at_idx ON app_audit_log (at DESC)""",
    """CREATE INDEX IF NOT EXISTS app_audit_log_user_idx ON app_audit_log (user_id, at DESC)""",
)


def initialize_database() -> None:
    """Create the database schema, ensuring the target database exists first and standard data is seeded if empty."""
    import psycopg
    from psycopg import sql

    # 1. Ensure the database itself exists on localhost PostgreSQL
    try:
        conn_info = psycopg.conninfo.conninfo_to_dict(config.DATABASE_URL)
        target_db = conn_info.get("dbname", "one_radar")
        postgres_url = psycopg.conninfo.make_conninfo(
            **{**conn_info, "dbname": "postgres"}
        )
        with psycopg.connect(postgres_url, autocommit=True) as sys_conn:
            with sys_conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target_db,))
                if not cur.fetchone():
                    cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target_db)))
    except Exception:
        pass  # If connecting as postgres or database creation fails, proceed to connect() retry loop

    # 2. Connect to the target database and execute table initializations
    for attempt in range(30):
        try:
            with connect() as conn:
                for statement in SCHEMA_SQL:
                    try:
                        conn.execute(statement)
                    except (
                        psycopg.errors.UniqueViolation,
                        psycopg.errors.DuplicateObject,
                        psycopg.errors.DuplicateTable,
                    ):
                        # Schema object already exists from a previous run — safe to skip.
                        conn.rollback()

                # Seed initial HRMS records only if app_records is empty and SEED_INITIAL_HRMS_DATA is enabled
                # In production environments (ENV=production), synthetic data is never automatically seeded.
                try:
                    import os
                    env_name = os.getenv("ENVIRONMENT", os.getenv("APP_ENV", "development")).lower()
                    seed_enabled = os.getenv("SEED_INITIAL_HRMS_DATA", "false").lower() in ("1", "true", "yes")
                    if env_name not in ("production", "prod") and seed_enabled:
                        with conn.cursor() as cur:
                            cur.execute("SELECT count(*) as c FROM app_records WHERE collection = 'employees'")
                            res = cur.fetchone()
                            if res and (res["c"] == 0 or res[0] == 0):
                                _seed_initial_hrms_data(conn)

                            cur.execute("SELECT count(*) as c FROM app_records WHERE collection = 'visits'")
                            res_v = cur.fetchone()
                            if res_v and (res_v["c"] == 0 or res_v[0] == 0):
                                try:
                                    from populate_all_modules_sample_data import seed_all_records
                                    seed_all_records(conn)
                                except Exception:
                                    pass
                except Exception as seed_err:
                    pass
            return
        except (psycopg.OperationalError, PoolTimeout):
            if attempt == 29:
                raise
            time.sleep(1)


def _seed_initial_hrms_data(conn: psycopg.Connection) -> None:
    """Seed comprehensive initial HRMS dataset directly in PostgreSQL so empty tables/charts are populated."""
    from psycopg.types.json import Jsonb
    import json
    from datetime import date, timedelta

    today = date.today()
    today_str = today.isoformat()
    cur_m = today_str[:7]
    yesterday_str = (today - timedelta(days=1)).isoformat()
    last_week_str = (today - timedelta(days=5)).isoformat()

    orgunits = [
        {"id": "ou_rd", "name": "R&D", "type": "Department"},
        {"id": "ou_ops", "name": "Operations", "type": "Department"},
        {"id": "ou_qa", "name": "Quality Assurance", "type": "Department"},
        {"id": "ou_sales", "name": "Sales & Trading", "type": "Department"},
        {"id": "ou_chem", "name": "Specialty Chemicals", "type": "Division"},
    ]

    hrsettings = {
        "id": "main",
        "ptState": "Maharashtra",
        "basicPct": 50,
        "hraPct": 40,
        "pfCeiling": 15000,
        "pfOnCeiling": True,
        "pfAdminPct": 1,
        "esiCeiling": 21000,
        "esiEe": 0.75,
        "esiEr": 3.25,
        "consultantTdsPct": 10,
        "probationMonths": 6,
        "noticeDays": 30,
        "satOff": "2nd4th",
        "leave": {"CL": 12, "SL": 12, "EL": 18, "elCarryMax": 30, "ML": 182, "PL": 15},
        "holidays": [
            {"date": f"{today.year}-01-26", "name": "Republic Day", "optional": False},
            {"date": f"{today.year}-08-15", "name": "Independence Day", "optional": False},
            {"date": f"{today.year}-10-02", "name": "Gandhi Jayanti", "optional": False},
            {"date": f"{today.year}-11-01", "name": "Diwali", "optional": False},
            {"date": f"{today.year}-12-25", "name": "Christmas", "optional": True},
        ],
    }

    employees = [
        {
            "id": "em_rahul",
            "name": "Rahul Sharma",
            "code": "OC001",
            "designation": "Head of People Operations",
            "grade": "M3",
            "departmentId": "ou_ops",
            "divisionId": "ou_chem",
            "managerId": "",
            "type": "Full-time",
            "doj": f"{today.year - 2}-04-01",
            "location": "Navi Mumbai",
            "workMode": "Office",
            "regime": "new",
            "email": "rahul.sharma@oneradar.com",
            "phone": "+91 98200 11223",
            "gender": "Male",
            "dob": "1988-06-15",
            "pan": "ABCPS1234F",
            "aadhaar4": "7890",
            "uan": "100987654321",
            "esicNo": "",
            "bankName": "HDFC Bank",
            "ifsc": "HDFC0001234",
            "acct": "50100234567890",
            "emergency": "Pooja Sharma (Spouse) - 98200 11224",
            "address": "B-402, Palm Beach Residency, Vashi, Navi Mumbai",
            "ctcAnnual": 1800000,
            "probationMonths": 6,
            "confirmed": f"{today.year - 2}-10-01",
            "noticeDays": 30,
            "bonusAnnual": 150000,
            "d80C": 150000,
            "d80D": 25000,
            "dHRA": 180000,
            "elOpening": 12,
            "pf": True,
            "docs": [
                {"id": "doc_pan_01", "cat": "pan", "name": "PAN_Card.pdf", "size": 124500, "verified": {"by": "Admin", "at": today_str}},
                {"id": "doc_app_01", "cat": "appt", "name": "Appointment_Letter.pdf", "size": 250000, "verified": {"by": "Admin", "at": today_str}},
                {"id": "doc_pass_01", "cat": "passport", "name": "Passport_Copy.pdf", "size": 310000, "expiry": f"{today.year + 5}-10-15"},
            ]
        },
        {
            "id": "em_priya",
            "name": "Priya Patel",
            "code": "OC002",
            "designation": "Senior Chemical Research Scientist",
            "grade": "T4",
            "departmentId": "ou_rd",
            "divisionId": "ou_chem",
            "managerId": "em_rahul",
            "type": "Full-time",
            "doj": f"{today.year - 1}-07-15",
            "location": "Navi Mumbai",
            "workMode": "Office",
            "regime": "new",
            "email": "priya.patel@oneradar.com",
            "phone": "+91 98199 44332",
            "gender": "Female",
            "dob": "1992-09-21",
            "pan": "BCEPP5678G",
            "aadhaar4": "4512",
            "uan": "100987654322",
            "esicNo": "",
            "bankName": "ICICI Bank",
            "ifsc": "ICIC0000104",
            "acct": "010405501234",
            "emergency": "Nitin Patel (Father) - 98199 44330",
            "address": "Flat 12, Green Acres, Sector 17, Vashi, Navi Mumbai",
            "ctcAnnual": 1440000,
            "probationMonths": 6,
            "confirmed": f"{today.year - 1}-12-15",
            "noticeDays": 30,
            "bonusAnnual": 100000,
            "elOpening": 8,
            "pf": True,
            "docs": [
                {"id": "doc_pan_02", "cat": "pan", "name": "PAN_Priya.pdf", "size": 115000, "verified": {"by": "Rahul Sharma", "at": today_str}},
                {"id": "doc_m12_02", "cat": "grad", "name": "PhD_Degree_Certificate.pdf", "size": 420000, "verified": {"by": "Rahul Sharma", "at": today_str}},
            ]
        },
        {
            "id": "em_amit",
            "name": "Amit Deshmukh",
            "code": "OC003",
            "designation": "Quality Assurance Specialist",
            "grade": "T2",
            "departmentId": "ou_qa",
            "divisionId": "ou_chem",
            "managerId": "em_rahul",
            "type": "Full-time",
            "doj": f"{today.year}-01-10",
            "location": "Navi Mumbai",
            "workMode": "Office",
            "regime": "new",
            "email": "amit.deshmukh@oneradar.com",
            "phone": "+91 97690 88776",
            "gender": "Male",
            "dob": "1996-03-12",
            "pan": "CQAPD9012K",
            "aadhaar4": "9921",
            "uan": "100987654323",
            "esicNo": "",
            "bankName": "State Bank of India",
            "ifsc": "SBIN0000300",
            "acct": "30456789012",
            "emergency": "Sunita Deshmukh (Mother) - 97690 88770",
            "address": "C-14, Shanti Nagar, Nerul, Navi Mumbai",
            "ctcAnnual": 720000,
            "probationMonths": 6,
            "noticeDays": 30,
            "bonusAnnual": 50000,
            "elOpening": 3,
            "pf": True,
            "docs": [
                {"id": "doc_pan_03", "cat": "pan", "name": "PAN_Amit.pdf", "size": 130000},
            ]
        },
        {
            "id": "em_sneha",
            "name": "Sneha Kulkarni",
            "code": "OC004",
            "designation": "Trading Desk Analyst",
            "grade": "S2",
            "departmentId": "ou_sales",
            "divisionId": "ou_chem",
            "managerId": "em_rahul",
            "type": "Full-time",
            "doj": f"{today.year}-02-01",
            "location": "Navi Mumbai",
            "workMode": "Office",
            "regime": "new",
            "email": "sneha.kulkarni@oneradar.com",
            "phone": "+91 99300 55441",
            "gender": "Female",
            "dob": "1998-11-04",
            "pan": "DHYPK3344M",
            "aadhaar4": "6631",
            "uan": "100987654324",
            "esicNo": "",
            "bankName": "Axis Bank",
            "ifsc": "UTIB0000020",
            "acct": "918010023456789",
            "emergency": "Milind Kulkarni (Father) - 99300 55440",
            "address": "A-201, Highland Park, Kharghar, Navi Mumbai",
            "ctcAnnual": 840000,
            "probationMonths": 6,
            "noticeDays": 30,
            "bonusAnnual": 60000,
            "elOpening": 2,
            "pf": True,
            "docs": [
                {"id": "doc_pan_04", "cat": "pan", "name": "PAN_Sneha.pdf", "size": 98000, "verified": {"by": "Rahul Sharma", "at": today_str}},
            ]
        }
    ]

    attendance_records = [
        {"id": f"{today_str}_em_rahul", "date": today_str, "empId": "em_rahul", "s": "P", "in": "09:15", "out": "18:30", "by": "device"},
        {"id": f"{today_str}_em_priya", "date": today_str, "empId": "em_priya", "s": "W", "in": "09:30", "out": "18:45", "by": "self"},
        {"id": f"{today_str}_em_amit", "date": today_str, "empId": "em_amit", "s": "P", "in": "09:10", "out": "18:15", "by": "device"},
        {"id": f"{today_str}_em_sneha", "date": today_str, "empId": "em_sneha", "s": "P", "in": "09:20", "out": "18:25", "by": "device"},
        {"id": f"{yesterday_str}_em_rahul", "date": yesterday_str, "empId": "em_rahul", "s": "P", "in": "09:05", "out": "18:20", "by": "device"},
        {"id": f"{yesterday_str}_em_priya", "date": yesterday_str, "empId": "em_priya", "s": "P", "in": "09:15", "out": "18:30", "by": "device"},
        {"id": f"{yesterday_str}_em_amit", "date": yesterday_str, "empId": "em_amit", "s": "P", "in": "09:25", "out": "18:10", "by": "device"},
        {"id": f"{yesterday_str}_em_sneha", "date": yesterday_str, "empId": "em_sneha", "s": "P", "in": "09:00", "out": "18:00", "by": "device"},
    ]

    leaves = [
        {
            "id": "lv_001",
            "empId": "em_priya",
            "type": "CL",
            "from": (today + timedelta(days=2)).isoformat(),
            "to": (today + timedelta(days=3)).isoformat(),
            "half": False,
            "days": 2,
            "reason": "Personal family event",
            "status": "Pending",
            "appliedAt": today_str,
        },
        {
            "id": "lv_002",
            "empId": "em_amit",
            "type": "SL",
            "from": last_week_str,
            "to": last_week_str,
            "half": False,
            "days": 1,
            "reason": "Viral fever",
            "status": "Approved",
            "appliedAt": last_week_str,
            "decidedBy": "Rahul Sharma",
            "decidedAt": last_week_str,
        }
    ]

    claims = [
        {
            "id": "cl_001",
            "empId": "em_priya",
            "date": yesterday_str,
            "category": "Travel",
            "amount": 2450,
            "ref": "UBER-88912",
            "desc": "Client site visit travel to Thane MIDC",
            "files": [],
            "status": "Pending",
            "createdAt": yesterday_str,
        },
        {
            "id": "cl_002",
            "empId": "em_sneha",
            "date": last_week_str,
            "category": "Client entertainment",
            "amount": 4200,
            "ref": "INV-7731",
            "desc": "Dinner meeting with polymer distributor",
            "files": [],
            "status": "Approved",
            "decidedBy": "Rahul Sharma",
            "decidedAt": yesterday_str,
            "createdAt": last_week_str,
        }
    ]

    jobs = [
        {
            "id": "jb_chem_01",
            "title": "Senior Formulation Chemist",
            "departmentId": "ou_rd",
            "managerId": "em_priya",
            "location": "Navi Mumbai",
            "openings": 2,
            "filled": 0,
            "budget": 1600000,
            "postedAt": f"{today.year}-03-01",
            "status": "Open",
            "jd": "Master's or PhD in Chemistry with 5+ years experience in polymer synthesis.",
        },
        {
            "id": "jb_qa_01",
            "title": "Analytical Lab Specialist",
            "departmentId": "ou_qa",
            "managerId": "em_amit",
            "location": "Navi Mumbai",
            "openings": 1,
            "filled": 0,
            "budget": 800000,
            "postedAt": f"{today.year}-03-15",
            "status": "Open",
            "jd": "HPLC and GC-MS equipment operation and analytical method validation.",
        }
    ]

    candidates = [
        {
            "id": "cd_001",
            "name": "Dr. Ananya Joshi",
            "jobId": "jb_chem_01",
            "stage": "Interview",
            "source": "LinkedIn",
            "email": "ananya.joshi@example.com",
            "phone": "+91 98211 99887",
            "current": "Aarti Industries · Lead Chemist",
            "currentCtc": 1350000,
            "expectedCtc": 1600000,
            "noticeDays": 30,
            "rating": 4,
            "nextAt": (today + timedelta(days=4)).isoformat(),
            "notes": "Excellent presentation on catalytic hydrogenation pathways.",
            "addedAt": f"{today.year}-03-10",
        },
        {
            "id": "cd_002",
            "name": "Vikram Sethi",
            "jobId": "jb_qa_01",
            "stage": "Applied",
            "source": "Naukri",
            "email": "vikram.sethi@example.com",
            "phone": "+91 97123 44556",
            "current": "Cipla · QA Officer",
            "currentCtc": 650000,
            "expectedCtc": 800000,
            "noticeDays": 60,
            "rating": 3,
            "notes": "Good foundational knowledge of cGMP standards.",
            "addedAt": f"{today.year}-03-20",
        }
    ]

    reviews = [
        {
            "id": "rv_001",
            "empId": "em_priya",
            "cycle": f"FY{str(today.year)[2:]}-{str(today.year+1)[2:]} H1",
            "goals": [
                {"t": "Scale up Green Solvent Catalyst yield to >92%", "w": 40, "self": 4, "mgr": 4},
                {"t": "Publish 2 technical patent disclosures", "w": 30, "self": 5, "mgr": 4},
                {"t": "Mentor junior laboratory research fellows", "w": 30, "self": 4, "mgr": 5},
            ],
            "selfNote": "Achieved milestone yield targets ahead of schedule.",
            "mgrNote": "Exceptional leadership in catalytic research.",
            "status": "Closed",
            "final": 4.3,
            "createdAt": today_str,
        },
        {
            "id": "rv_002",
            "empId": "em_amit",
            "cycle": f"FY{str(today.year)[2:]}-{str(today.year+1)[2:]} H1",
            "goals": [
                {"t": "Maintain plant operational uptime above 98.5%", "w": 40, "self": 4, "mgr": 4},
                {"t": "Complete ISO 9001 internal QA/QC compliance audit", "w": 30, "self": 4, "mgr": 3},
                {"t": "Zero reportable safety incidents at plant site", "w": 30, "self": 5, "mgr": 5},
            ],
            "selfNote": "Plant achieved record 99.1% uptime with no safety infractions.",
            "mgrNote": "Solid execution throughout the cycle.",
            "status": "Manager review",
            "final": 4.1,
            "createdAt": today_str,
        },
        {
            "id": "rv_003",
            "empId": "em_sneha",
            "cycle": f"FY{str(today.year)[2:]}-{str(today.year+1)[2:]} H1",
            "goals": [
                {"t": "Achieve chemical trading volume quota of ₹5 Cr", "w": 50, "self": 4, "mgr": ""},
                {"t": "Acquire 5 new corporate distribution buyers", "w": 30, "self": 3, "mgr": ""},
                {"t": "Maintain customer credit collection within 30 days", "w": 20, "self": 4, "mgr": ""},
            ],
            "selfNote": "Exceeded volume target by 12%; 4 new distributors onboarded.",
            "mgrNote": "",
            "status": "Self review",
            "final": 3.7,
            "createdAt": today_str,
        },
        {
            "id": "rv_004",
            "empId": "em_rahul",
            "cycle": f"FY{str(today.year)[2:]}-{str(today.year+1)[2:]} H1",
            "goals": [
                {"t": "Lead RADAR trade platform modernization and compliance", "w": 40, "self": "", "mgr": ""},
                {"t": "Expand strategic supplier partnerships across APAC", "w": 30, "self": "", "mgr": ""},
                {"t": "Achieve division EBITDA profitability targets", "w": 30, "self": "", "mgr": ""},
            ],
            "selfNote": "",
            "mgrNote": "",
            "status": "Goals set",
            "final": 0,
            "createdAt": today_str,
        }
    ]

    payruns = [
        {
            "id": f"pay_{cur_m}",
            "month": cur_m,
            "status": "Draft",
            "adj": {},
            "lines": [
                {
                    "empId": "em_rahul",
                    "code": "EMP-001",
                    "name": "Rahul Sharma",
                    "dept": "Leadership & Strategy",
                    "gross": 200000,
                    "basic": 100000,
                    "hra": 40000,
                    "special": 60000,
                    "pfEmp": 1800,
                    "pfEmpr": 1800,
                    "pt": 200,
                    "tds": 22000,
                    "lop": 0,
                    "lopDays": 0,
                    "reimb": 0,
                    "net": 176000,
                    "ctc": 201800,
                },
                {
                    "empId": "em_priya",
                    "code": "EMP-002",
                    "name": "Dr. Priya Nair",
                    "dept": "Research & Development",
                    "gross": 150000,
                    "basic": 75000,
                    "hra": 30000,
                    "special": 45000,
                    "pfEmp": 1800,
                    "pfEmpr": 1800,
                    "pt": 200,
                    "tds": 14000,
                    "lop": 0,
                    "lopDays": 0,
                    "reimb": 2450,
                    "net": 136450,
                    "ctc": 151800,
                },
                {
                    "empId": "em_amit",
                    "code": "EMP-003",
                    "name": "Amit Patel",
                    "dept": "Plant Operations & Tech",
                    "gross": 100000,
                    "basic": 50000,
                    "hra": 20000,
                    "special": 30000,
                    "pfEmp": 1800,
                    "pfEmpr": 1800,
                    "pt": 200,
                    "tds": 7500,
                    "lop": 0,
                    "lopDays": 0,
                    "reimb": 0,
                    "net": 90500,
                    "ctc": 101800,
                },
                {
                    "empId": "em_sneha",
                    "code": "EMP-004",
                    "name": "Sneha Kulkarni",
                    "dept": "Sales & Commercial Desk",
                    "gross": 70000,
                    "basic": 35000,
                    "hra": 14000,
                    "special": 21000,
                    "pfEmp": 1800,
                    "pfEmpr": 1800,
                    "pt": 200,
                    "tds": 3500,
                    "lop": 0,
                    "lopDays": 0,
                    "reimb": 0,
                    "net": 64500,
                    "ctc": 71800,
                }
            ],
            "approvedBy": None,
        }
    ]

    sample_pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>\nendobj\n4 0 obj\n<< /Length 55 >>\nstream\nBT /F1 14 Tf 50 800 Td (Employee Payslip: Rahul Sharma - November 2026) Tj ET\nendstream\nendobj\nxref\n0 5\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n0000000115 00000 n \n0000000204 00000 n \ntrailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n312\n%%EOF"
    sample_payslips = [
        {
            "id": "ps_emp001_nov2026",
            "employee_id": "em_rahul",
            "employee_name": "Rahul Sharma",
            "employee_number": "EMP-001",
            "department": "Leadership & Strategy",
            "designation": "Head of People Operations",
            "pay_period": "November 2026",
            "period_key": "2026-11",
            "filename": "November_2026_Payslip.pdf",
            "file_id": "psf_emp001_nov2026",
            "size_bytes": len(sample_pdf_bytes),
            "upload_date": today_str,
            "status": "Processed",
            "uploaded_by": "Ashish Kumar",
            "created_at": f"{today_str}T09:00:00Z",
        }
    ]

    items_to_seed = [
        ("orgunits", orgunits),
        ("hrsettings", [hrsettings]),
        ("employees", employees),
        ("attendance", attendance_records),
        ("leaves", leaves),
        ("claims", claims),
        ("jobs", jobs),
        ("candidates", candidates),
        ("reviews", reviews),
        ("payruns", payruns),
        ("payslips", sample_payslips),
    ]

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO app_files (id, filename, content_type, size_bytes, owner_id, data)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            ("psf_emp001_nov2026", "November_2026_Payslip.pdf", "application/pdf", len(sample_pdf_bytes), "usr_ashish", sample_pdf_bytes),
        )
        for col_name, recs in items_to_seed:
            for rec in recs:
                rec_id = str(rec["id"])
                cur.execute(
                    """
                    INSERT INTO app_records (collection, id, data, updated_at)
                    VALUES (%s, %s, %s, now())
                    ON CONFLICT (collection, id) DO NOTHING
                    """,
                    (col_name, rec_id, Jsonb(rec)),
                )
        conn.commit()
