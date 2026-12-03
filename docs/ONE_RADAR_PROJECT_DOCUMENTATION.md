# One Radar — Complete End-to-End Project Documentation

---

## 1. Executive Summary & Platform Overview

**One Radar** is an enterprise-grade, integrated multi-domain platform engineered specifically for modern chemical trading, manufacturing, international commerce, and organizational operations. It bridges the historical gap between commercial deal-making, market price discovery, regulatory compliance, workforce orchestration, and physical premise security.

Historically, chemical trade and distribution companies have operated with disconnected tools:
* Sales and procurement teams rely on manual WhatsApp messages, scattered spreadsheets, and unverified broker quotes.
* Trade desks struggle to track international market prices against real-world customs clearing rates.
* Financial controllers manage cash flow, letters of credit (LCs), and multi-currency exposure through legacy desktop accounting packages.
* Human Resources and front office teams operate isolated tools for attendance, payroll calculation, employee requests, and visitor paper logs.

**One Radar consolidates these fragmented domains into a unified, high-performance operational cockpit.**

```mermaid
flowchart TD
    subgraph Client Layer ["Client Tier (Browser / React 19 SPA)"]
        UI["Unified Cockpit Interface\n• Multi-Currency (₹ / $)\n• Dark/Light Theme\n• Dynamic Collapsible Rail"]
        WS["Reactive Workspace Engine\n(Polling every 2s, optimistic mutations, local cache)"]
        UI <--> WS
    end

    subgraph Gateway ["Gateway & Security Layer"]
        Proxy["Vite Proxy / Nginx Gateway"]
        Auth["Session Gate & PBKDF2 Auth\n(HttpOnly, SameSite=Strict)"]
        RateLimit["Sliding-Window IP Rate Limiter"]
        Audit["Mutating Audit Logger"]
    end

    subgraph Backend ["Application Backend (FastAPI / Python 3.11+)"]
        API["REST Endpoint Routers\n• Collections CRUD\n• Market Radar / Comtrade\n• Reevol Supplier Finder\n• Spot FX Engine\n• Groq AI Assistant\n• Files & BLOB Storage"]
        Policies["Collection Security Policies\n(Role Gates: Admin, Finance, HR, Sales)"]
    end

    subgraph DataLayer ["Data & Storage Layer (PostgreSQL 17)"]
        PG_Rec[("app_records\nJSONB Document Store")]
        PG_Trade[("comtrade_trades\nRelational Trade DB")]
        PG_Files[("app_files\nBinary Document Vault")]
        PG_Audit[("app_audit_log\nImmutable Audit Trail")]
        PG_Sess[("app_sessions\nToken Hashes")]
    end

    subgraph External ["Phase 1 External Integrations"]
        Comtrade["UN Comtrade Trade API\n(Primary & Secondary Keys)"]
        Reevol["Reevol Directory API\n(China Chemical Suppliers)"]
        FX["ExchangeRate-API\n(Live USD/INR FX Rates)"]
        Groq["Groq / NVIDIA NIM API\n(LLM Business Assistant)"]
    end

    WS <--> Proxy
    Proxy --> Auth --> RateLimit --> Audit --> API
    API --> Policies
    Policies <--> PG_Rec
    Policies <--> PG_Trade
    Policies <--> PG_Files
    Policies <--> PG_Audit
    Policies <--> PG_Sess

    API <--> Comtrade
    API <--> Reevol
    API <--> FX
    API <--> Groq
```

---

## 2. Technology Stack & System Architecture

The One Radar platform is built upon a modern, cloud-native decoupled architecture designed for high throughput, data consistency, and low latency.

### 2.1 Technology Matrix

| Layer | Component | Version / Technology | Key Architectural Responsibility |
| :--- | :--- | :--- | :--- |
| **Frontend** | Framework | React 19, TypeScript | Reactive, component-driven user interface. |
| | Build Tooling | Vite 6, Bun, Rolldown | High-speed bundling, hot module reloading (HMR), static compilation. |
| | Routing & State | TanStack Router, TanStack Query | Type-safe URL routing and server-state caching. |
| | UI & Styling | Tailwind CSS 4, Radix UI Primitives | Responsive layouts, accessible dialogs, popovers, select fields. |
| | Workspace Store | `WorkspaceProvider` (`ws.tsx`) | Global application state, polling every 2s, optimistic mutations. |
| **Backend** | Framework | FastAPI (Python 3.11+) | Asynchronous high-concurrency REST API, OpenAPI docs generation. |
| | ASGI Server | Uvicorn | Production-ready ASGI server. |
| | Database Client | `psycopg` 3 (`psycopg_pool`) | Asynchronous and synchronous pooled PostgreSQL connections. |
| | Configuration | `python-dotenv`, Pydantic Settings | Environment-driven, twelve-factor app configuration. |
| **Database** | Database Engine | PostgreSQL 17 (Alpine) | Dual storage paradigm: JSONB document engine + relational tables. |
| | BLOB Storage | PostgreSQL `BYTEA` (`app_files`) | Secure file attachments, receipts, employee KYC, visitor photos. |
| **Infrastructure** | Containerization | Docker & Docker Compose | Multi-stage production container builds, isolated internal networks. |
| | Reverse Proxy | Nginx with SSL Termination | Rate limiting, static file caching, gateway routing, HTTPS enforcement. |
| **External APIs** | Trade Intelligence | UN Comtrade Trade Data API | International trade flows, customs declarations, import/export unit values. |
| | Supplier Sourcing | Reevol Supplier Directory API | Chinese chemical supplier verification, manufacturer discovery. |
| | Currency Rates | ExchangeRate-API | Real-time foreign exchange spot rate feeds (USD, INR, EUR, CNY). |
| | Intelligence AI | Groq Cloud / NVIDIA NIM | High-throughput LLM chat assistant (`openai/gpt-oss-120b`). |

---

### 2.2 Dual-Paradigm Database Design

One Radar adopts a dual database strategy within PostgreSQL 17 to optimize both development agility and analytical query performance:

1. **Document-Relational Hybrid (`app_records`)**:
   ```sql
   CREATE TABLE IF NOT EXISTS app_records (
       collection  text NOT NULL,
       id          text NOT NULL,
       data        jsonb NOT NULL,
       updated_at  timestamptz NOT NULL DEFAULT now(),
       PRIMARY KEY (collection, id)
   );
   CREATE INDEX IF NOT EXISTS app_records_collection_idx ON app_records(collection);
   CREATE INDEX IF NOT EXISTS app_records_updated_at_idx ON app_records(updated_at);
   ```
   * Handles 50+ dynamic business collections (Orders, Invoices, Buyers, Employees, Leaves, Visits, Tasks, Projects, etc.).
   * Eliminates schema migration bottlenecks while allowing PostgreSQL GIN indexing on nested JSON fields.

2. **Specialized High-Performance Relational Tables**:
   * `comtrade_trades`: Normalized storage for millions of UN trade records (period, reporter, partner, HS code, flow code, weight, USD value, trade unit value).
   * `comtrade_sync_state`: Tracks synchronization checkpoints, rate limits, and error conditions per HS code.
   * `comtrade_reference_countries`: Reference codes for UN Comtrade reporting entities.
   * `app_files`: Storage for binary documents (`id`, `content_type`, `size_bytes`, `file_name`, `file_data BYTEA`, `created_at`).
   * `app_sessions`: Secure session token hashes, expiration tracking, and user mappings.
   * `app_audit_log`: Non-blocking immutable log of every mutating HTTP request.

---

### 2.3 Security, Authentication & Governance

* **Password Security**: Cryptographic PBKDF2-HMAC-SHA256 password hashing with 310,000 iterations. Transparent on-the-fly upgrade of legacy SHA-256 hashes upon successful authentication.
* **Session Lifecycle**: Random 32-byte cryptographic tokens stored only as SHA-256 hashes in PostgreSQL. Transmitted via `HttpOnly`, `SameSite=Strict`, `Secure` cookies (`one_radar_session`) with 7-day TTL.
* **Role-Based Access Control (RBAC)**:
  * Strict collection-level and router-level security gates.
  * System roles: `Admin`, `Finance`, `Sales`, `HR`, `Logistics`, `User`.
  * Dedicated collection policies (`CollectionPolicy.read_roles` / `CollectionPolicy.write_roles`) prevent unauthorized cross-department data tampering (e.g. only `Admin` and `HR` can mutate `employees` and `payruns`).
* **Sliding-Window Rate Limiting**:
  * Implemented in `core/rate_limit.py` using sliding timestamps.
  * Distinct thresholds: Reads (120 req/min), Writes (30 req/min), Auth attempts (10 req/min), Burst allowance (+20). Health check endpoints and local Docker network calls are whitelisted.
* **Audit Trail Engine**:
  * FastAPI middleware (`core/audit.py`) intercepts all mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`).
  * Captures client IP, user ID, HTTP method, route path, status code, execution duration, and payload differences.

---

## 3. Phase 1: Core System & External API Integrations

Phase 1 established the business engine, data architecture, security perimeter, and all external integration pipelines.

```mermaid
sequenceDiagram
    autonumber
    actor User as Commercial Trader / Analyst
    participant UI as React UI (Market Radar / Finder / Chat)
    participant API as FastAPI Backend (/api/*)
    participant DB as PostgreSQL 17
    participant UN as UN Comtrade API
    participant RV as Reevol API
    participant FX as ExchangeRate-API
    participant AI as Groq / NVIDIA NIM

    Note over User, AI: 1. Trade Intelligence & Price vs China Workflow
    User->>UI: Select Chemical (e.g. Titanium Dioxide / 320611)
    UI->>API: GET /api/market-radar/price-vs-china?hs_code=320611
    API->>DB: Query local cached trades (comtrade_trades)
    alt Data missing or Admin triggers Sync
        API->>UN: Fetch trade flows (Primary Key with Secondary Failover)
        UN-->>API: Trade records (Weight, USD Value, Flows)
        API->>DB: Upsert normalized records into comtrade_trades
    end
    API-->>UI: Paginated trade series + Price vs China unit value ($/MT)

    Note over User, AI: 2. Supplier Discovery & Verification
    User->>UI: Search Supplier (HS Code or Chemical Name)
    UI->>API: GET /api/finder/suppliers?q=Titanium+Dioxide
    API->>RV: Query Chinese chemical supplier directory
    RV-->>API: Supplier directory raw response
    API->>API: Translate Chinese cities to English & format badges
    API-->>UI: English-translated supplier profiles, export stats, badges

    Note over User, AI: 3. Spot FX Rate Engine
    UI->>API: GET /api/fx/latest
    API->>FX: Query latest USD base rates
    FX-->>API: Current currency conversion factors
    API-->>UI: USD/INR, EUR/INR rate cached for 1 hour

    Note over User, AI: 4. Executive Context-Aware AI Chat
    User->>UI: Ask Assistant: "Summarize pending shipments and cash gap"
    UI->>API: POST /api/chat with user query & recent turns
    API->>DB: Fetch live system snapshot (Orders, Invoices, Cash, HR)
    API->>AI: Send prompt with dynamic business context snapshot
    AI-->>API: High-speed LLM response
    API-->>UI: Render markdown response in chat bubble
```

---

### 3.1 UN Comtrade API Integration (`backend/routers/market_radar.py`, `core/comtrade.py`)

* **Purpose**: Ingest official United Nations Comtrade international customs data to track global chemical movements and benchmark import/export prices against Chinese domestic export averages.
* **Dual-Key Failover Architecture**:
  * Utilizes `COMTRADE_PRIMARY_API_KEY` and `COMTRADE_SECONDARY_API_KEY` to guarantee uninterrupted operational continuity.
  * Automatic failover switches to the secondary key on authentication errors (HTTP 401/403).
  * Rate-limit failover (HTTP 429) is controlled via `COMTRADE_SECONDARY_ON_RATE_LIMIT`.
* **Calculation Engine**:
  $$\text{Trade Unit Value (US\$/MT)} = \frac{\text{Trade Value (USD)}}{\text{Net Weight (kg)}} \times 1000$$
  * Strictly computed only when both trade value and net weight are non-zero and positive.
* **Implemented Endpoints**:
  * `GET /api/market-radar/price-vs-china`: Filtered, paginated trade flows with trade unit values.
  * `GET /api/market-radar/price-vs-china/trend`: Multi-period pricing trend series for specific HS codes.
  * `GET /api/market-radar/price-vs-china/status`: Sync health, record volume, and API quota utilization.
  * `GET /api/market-radar/price-vs-china/countries`: Reference list of reporter and partner countries.
  * `POST /api/market-radar/price-vs-china/sync`: Administrative synchronization trigger with period caps.
  * `GET /api/market-radar/buyer-price-benchmark`: Historical trade benchmark comparing domestic buyer purchase prices with customs declaration benchmarks.

---

### 3.2 Reevol Global Supplier Directory API (`backend/routers/suppliers.py`, `core/reevol.py`)

* **Purpose**: Direct access to verified Chinese chemical manufacturers, production capacities, and trading entities without leaving the One Radar cockpit.
* **Security & Throttling Controls**:
  * API keys (`REEVOL_API_KEY`) are kept isolated on the backend server.
  * Request rate-limiter enforces a minimum interval of 0.2s (300 requests/minute ceiling).
  * In-process response cache with a 30-minute TTL (`REEVOL_CACHE_TTL_SECONDS = 1800`) to prevent redundant upstream requests.
* **Translation & Verification Pipeline**:
  * Automatically resolves Chinese provincial administrative regions and industrial cities into clear English.
  * Evaluates entity types (`manufacturer` vs `trading_company`), business licenses, and export verification status.
* **Implemented Endpoints**:
  * `GET /api/finder/suppliers`: Query suppliers by HS code, product name, country, and business category.

---

### 3.3 Spot Foreign Exchange (FX) Engine (`backend/routers/fx.py`)

* **Purpose**: Powers real-time multi-currency conversions across orders, invoices, raw material costing, and cash forecasting.
* **Integration Features**:
  * Fetches spot rates from `ExchangeRate-API` for USD, INR, EUR, and CNY.
  * In-memory cache with 1-hour TTL (`_CACHE_TTL_SECONDS = 3600`) ensures high responsiveness while protecting API quotas.
  * Dynamic fallback to last-known good rate during upstream provider outages.
* **Implemented Endpoints**:
  * `GET /api/fx/latest`: Returns current USD→INR exchange rate and freshness timestamp.

---

### 3.4 Groq / NVIDIA NIM AI Chat Assistant (`backend/routers/chat.py`, `config.py`)

* **Purpose**: Executive AI copilot that answers analytical, financial, operational, and HR queries using real-time system context.
* **Context Snapshot Generation**:
  * The backend compiles a dynamic snapshot of the live database state prior to invoking the LLM:
    * Current cash position and bank balances.
    * Active orders grouped by execution stage.
    * Overdue receivables and high-risk buyer flags.
    * Active HR headcount, leave requests, and pending approvals.
  * Optimizes token size and enforces token trimming to prevent exceeding TPM (Tokens Per Minute) ceilings.
* **Implemented Endpoints**:
  * `GET /api/chat/status`: Verifies LLM upstream connectivity and model availability.
  * `POST /api/chat`: Submits chat turns along with system snapshot; returns full conversational completion.

---

### 3.5 Core Business Modules (Phase 1 Portfolio)

In addition to the integrations above, Phase 1 includes the core business suites:
1. **Sales & Orders Desk**: Order pipeline (`orders`), shipment tracking, bill of lading (BL) management, stage progression (Proforma $\to$ Order Placed $\to$ Production $\to$ Shipped $\to$ Custom Cleared $\to$ Delivered).
2. **Invoicing & Cash Flow**: Invoicing management (`invoices`), payment collection schedules, receivables aging analysis, and credit limits.
3. **CFO & Finance MIS**: Fixed assets, Chart of Accounts (`coa`), General Ledger (`ledger`), Journal entries (`journals`), Profit & Loss statements, and Cash forecasting.
4. **Counterparty & Credit Risk**: Counterparty directory (`buyers`), credit scores, ECGC cover monitoring, bank guarantees, and default early-warning flags.
5. **Trade Finance**: Bill discounting, TReDS register (`treds`), Letter of Credit (LC) tracking, and forward contracts hedging book (`forwards`, `hedgeset`).
6. **Chemical Intelligence & Labs**: Chemical library (`chemlib`), structural formula lookup, candidate curve-fitting lab, raw material pricing tracker (`rmprices`), and product costing sheets (`costings`).
7. **CRM & Pipeline**: Lead generation (`leads`), client accounts (`accounts`), contacts directory (`contacts`), sales pipeline deals, and forecasting.

---

## 4. Phase 2: The Last Four Modules (Deep Dive)

Phase 2 completed the operational transformation of One Radar by introducing four essential workplace and human capital modules:
1. **Work & Todos**
2. **HRMS (Human Resource Management System)**
3. **MY HR (Employee Self-Service / ESS)**
4. **VISITOR LOGS (Front Desk & Facility Security)**

```mermaid
graph TD
    subgraph P2 ["Phase 2 Module Architecture"]
        subgraph Mod1 ["1. Work & Todos"]
            W1["My To-dos (todo)\nNatural Syntax: @, #, !"]
            W2["Team Board (wboard)\nKanban & List Views"]
            W3["Workload (wload)\nCapacity & Reassignment"]
            W4["Projects (wproj)\nDeliverables & Progress"]
            W5["Work Inputs (in-work)\nRapid Allocation"]
        end

        subgraph Mod2 ["2. HRMS Master"]
            H1["HRM-01: Employee Master\nPAN/IFSC/Aadhaar Masking"]
            H2["HRM-02: Document Vault\nKYC & Contracts (app_files)"]
            H3["HRM-03: Attendance\nBiometric Devices & Shift Logs"]
            H4["HRM-04: Leave Engine\nBalance Accounting & Rules"]
            H5["HRM-05: Payroll Run\nIndian CTC, PF, ESIC, TDS"]
            H6["HRM-06: Expense Claims\nReceipts & Approvals"]
            H7["HRM-07: HR Dashboard\nHeadcount & Attrition"]
        end

        subgraph Mod3 ["3. MY HR (ESS)"]
            E1["ESS-01: Overview & Punch\n1-Click In/Out Timer"]
            E2["ESS-02: My Payslips\nPrint/Download View"]
            E3["ESS-03: Leave & Attendance\nRequest & Regularisation"]
            E4["ESS-04: My Documents\nKYC & Company Files"]
            E5["ESS-05: My Claims\nReimbursement Submission"]
            E6["ESS-06: My Team\nManagerial Approvals"]
        end

        subgraph Mod4 ["4. Visitor Logs"]
            V1["Front Desk (vdesk)\nReception Kiosk Mode"]
            V2["Pre-Registration (vexpected)\n6-Digit Code & WhatsApp Invite"]
            V3["On Site Now (vtoday)\nFire Drill Evacuation List"]
            V4["Visitor Badge (vbadge)\nInstant Photo & Pass Print"]
            V5["Visitor Log (vlog)\nAudit Trail & CSV Export"]
            V6["Visitor Settings (vsettings)\nNDA & Device Pairing"]
        end
    end
```

---

### 4.1 Module 1: Work & Todos

The Work & Todos suite orchestrates cross-department execution, task allocation, and project deadlines across commercial trading, operations, and administrative functions.

#### 4.1.1 Architectural Capabilities & Submodules

* **My To-dos (`todo`)**:
  * Unified personal cockpit displaying all tasks owned by or assigned to the authenticated user.
  * **Natural Language Smart Input**: Allows users to type natural expressions that automatically parse into structured fields:
    * Dates: `today`, `tomorrow`, `friday`, `15/11`
    * Priorities: `!high`, `!urgent`, `!low`
    * Delegations: `@username` (assigns task to a colleague)
    * Projects: `#project-name` (links task to a project)
  * **Four Dynamic KPI Metrics**: Overdue count (highlighted in red alarm when $>0$), Due Today count (with completed today counter), Next 7 Days workload, and Waiting on Others (delegated assignments).
  * Structured view buckets: Overdue, Today, Next 7 Days, Later, No Date, and Collapsible Done history.
  * Integrated CRM Sales Follow-up panel showing urgent pipeline activities.

* **Team Board (`wboard`)**:
  * Interactive Kanban workflow spanning four primary columns: `Todo`, `In progress`, `Waiting`, and `Done` (retained for 14 days).
  * **Dual View Switcher**:
    * **Kanban Board View**: Drag-and-drop cards showing project color ribbons, avatar initials, checklist progress (`☑ 2/5`), priority badges, and due dates.
    * **List View**: Detailed tabular view rendering task title, assignee, project, status chip, priority, due date, estimated hours, and edit actions.
  * Multi-dimensional filtering: Filter by Team Member (including `Unassigned`), Project, and Priority.

* **Workload Balancing (`wload`)**:
  * Real-time capacity utilization analysis measuring open task commitments against a weekly threshold (default 40 hours/week).
  * Visual horizontal bar chart illustrating workload distribution per team member with color-coded threshold triggers ($>100\%$ capacity in red, $>80\%$ in amber).
  * **Unassigned Task Desk**: Lists unowned items with single-click assignment dropdowns.
  * Individual member breakdown cards with expandable task lists and inline re-allocation controls.

* **Projects & Deliverables (`wproj`)**:
  * Multi-task initiative tracking for plant audits, customer audits, product launches, and IT implementations.
  * Visual progress bars calculating percentage of completed tasks ($Done / Total \times 100\%$).
  * Comprehensive project metadata: Project Owner, Target Completion Date, Associated Team Members, and Execution Status.
  * One-click transition to filtered project boards.

* **Work Inputs (`in-work`)**:
  * Console for rapid task entry, bulk task assignments, recurring standard checklists, and template usage.

#### 4.1.2 Data Schema Reference (`work`, `projects`)

```json
{
  "id": "wrk-1092",
  "title": "Send sample analysis certificate to BASF Ludwigshafen",
  "assignee": "ashish.kumar",
  "owner": "admin",
  "project": "proj-q4-export",
  "status": "In progress",
  "priority": "High",
  "due": "2026-11-12",
  "estHours": 3.5,
  "checklist": [
    {"text": "Request Lab GC-MS test report", "done": true},
    {"text": "Verify purity exceeds 99.5%", "done": true},
    {"text": "Attach COA to customer email", "done": false}
  ],
  "doneAt": null,
  "personal": false
}
```

---

### 4.2 Module 2: HRMS (Human Resource Management System)

The HRMS suite provides an enterprise-grade human capital and payroll solution strictly aligned with Indian statutory regulations and role-based data security.

#### 4.2.1 Statutory & Compliance Requirements Covered

* **HRM-01: Employee Master (`employees`, `orgunits`, `roles`)**:
  * Centralized employee master covering personal, contractual, compensation, and statutory credentials.
  * **Strict Statutory Validations**:
    * Permanent Account Number (PAN) Regex: `^[A-Z]{5}[0-9]{4}[A-Z]$`
    * Bank IFSC Code Regex: `^[A-Z]{4}0[A-Z0-9]{6}$`
    * Aadhaar Security: Full 12-digit Aadhaar numbers are never stored in cleartext; only the last 4 digits are retained and displayed (`•••• •••• 1234`).
  * **Data Masking Engine**: Non-HR viewers (e.g. Sales, General Staff) have sensitive financial and identifier fields automatically redacted:
    * PAN masked as `AB•••••F`.
    * Bank accounts and compensation details (`ctcAnnual`, `basicSalary`) omitted from API responses for non-privileged roles.

* **HRM-02: Document Vault (`app_files`, `employees`)**:
  * Secure, categorized employee document repository (KYC, Appointment Letters, Educational Proofs, Relieving Letters).
  * Backed by PostgreSQL binary storage (`app_files`) with session protection and audit logging.

* **HRM-03: Attendance Management (`attendance`, `attendance_regs`, `devices`)**:
  * Manages daily attendance, shift definitions, biometric hardware logs, and remote punch records.
  * Tracks in-time, out-time, total working hours, late arrivals, and half-day status.
  * **Regularisation Pipeline**: Allows employees to request attendance corrections with justification, routed to managers for formal approval.

* **HRM-04: Leave Management (`leaves`, `hrsettings`)**:
  * Rules engine for Paid Leave (PL/EL), Casual Leave (CL), Sick Leave (SL), and Loss of Pay (LOP).
  * Auto-tracks available balances, checks for calendar collisions, and calculates salary impact for unpaid leaves.

* **HRM-05: Payroll Processing (`payruns`)**:
  * Automated monthly payroll calculation engine:
    $$\text{Gross Earnings} = \text{Basic} + \text{HRA} + \text{Special Allowance} + \text{Conveyance}$$
    $$\text{Statutory Deductions} = \text{PF (Employee)} + \text{ESIC} + \text{Professional Tax (PT)} + \text{TDS}$$
    $$\text{Net Pay} = \text{Gross Earnings} - \text{Statutory Deductions} - \text{LOP Deductions}$$
  * Generates batch payruns, bank transfer payment files, and individual digitized payslips.

* **HRM-06: Expense Claims (`claims`)**:
  * Manages travel, business entertainment, client sampling, and out-of-pocket reimbursements.
  * File receipt attachment, multi-tier approvals, and payment disbursement tracking.

* **HRM-07: HR Executive Dashboard (`hrdash`)**:
  * Executive analytics: Active headcount, monthly payroll outflow, department distribution, leave calendars, and recruitment pipeline stats.

---

### 4.3 Module 3: MY HR (Employee Self-Service / ESS)

The MY HR portal gives employees a dedicated, personalized interface to manage their company lifecycle without HR staff intervention.

#### 4.3.1 Self-Service Submodules (ESS-01 to ESS-06)

* **ESS-01: Overview & Instant Punch (`hrme`)**:
  * Personalized landing page automatically bound to the logged-in session user (e.g. Ashish Kumar).
  * **1-Click Web Punch**: Single-button punch in/out with live session timer, shift indicator, and daily status badge.
  * Summary cards: Remaining leave balances, pending expense claims, and company announcements.

* **ESS-02: My Payslips (`mypay`, `hrslip`)**:
  * Instant access to historical monthly payslips.
  * Itemized breakdown of earnings, deductions, and employer contributions.
  * Clean, print-ready layout suitable for banking, loan applications, and tax filings.

* **ESS-03: My Leave & Attendance (`myleave`, `myatt`)**:
  * Leave application wizard showing live balance preview before submission.
  * Personal attendance ledger with color-coded day markers (Present, Late, Half-day, Holiday, Absent).
  * Single-click Attendance Regularisation submission button on flagged days.

* **ESS-04: My Documents & Profile (`myprofile`, `mydocs`)**:
  * View-only profile showing official designation, reporting manager, emergency contacts, and blood group.
  * Personal document vault: Upload updated KYC documents and download company policies.

* **ESS-05: My Claims (`myclaims`)**:
  * Fast submission form for expense reimbursements with receipt upload.
  * Real-time status tracker (Draft $\to$ Submitted $\to$ Approved $\to$ Paid).

* **ESS-06: My Team (`myteam`)**:
  * Dedicated view for team leads and managers.
  * Review, approve, or reject leave applications, attendance regularisations, and expense claims for direct reportees.

---

### 4.4 Module 4: VISITOR LOGS (Front Desk & Facility Security)

The Visitor Logs system transforms facility security, gate operations, and visitor management into a professional digital experience.

```mermaid
flowchart LR
    A[Pre-Registration\nHost registers guest\nin Expected Visitors] -->|Generates 6-digit PIN| B[WhatsApp Invite\nSent to Guest via wa.me]
    B --> C[Arrival at Reception\nKiosk Mode / Front Desk]
    C -->|Enter Code / Lookup| D[Fast Auto-Fill]
    C -->|Walk-in Registration| E[New Registration Form]
    D --> F[Camera Capture\nVisitor Badge Photo]
    E --> F
    F --> G[ID Check & NDA Consent\nGovt ID Last 4 Digits]
    G --> H[Badge Print & Check-in\nPass #, Host Alert, On Site]
    H --> I[Checkout\nDuration Logged, Audit Trail]
```

#### 4.4.1 Submodules & Operational Flow

* **Front Desk Reception Kiosk (`vdesk`, `vsettings`)**:
  * **Reception Kiosk Mode**: Full-screen reception view designed for lobby tablets and security guard desks.
  * **Visitor Registration**: Captures visitor full name, mobile number, organization, purpose of visit, host employee name, and government ID type with last 4 digits.
  * **Webcam Integration (`c91766e`)**: Direct browser camera access to capture visitor badge photos without third-party drivers. Photos are saved in `app_files`.
  * **Visitor Code Express Check-in**: Visitors with a pre-registered 6-digit code enter it to auto-populate all details in seconds.

* **Pre-Registration & Expected Visitors (`vexpected`)**:
  * Hosts can pre-register clients, auditors, or suppliers prior to their arrival.
  * Generates an automated 6-digit alphanumeric access code.
  * **One-Click WhatsApp Invite**: Formats an instant WhatsApp message link (`wa.me`) carrying arrival instructions, host contact details, and the 6-digit entry PIN.

* **Visitors On Site (`vtoday`)**:
  * Real-time operational display of all non-employees currently inside the premises.
  * **Emergency Fire Drill Evacuation List**: Instant one-click printable evacuation roster (`rep-print`) listing all visitors on site for safety compliance.
  * **Overstay Detection**: Automatically flags visitors who remain on site beyond the threshold configured in `vsettings` (e.g., $>8$ hours) with a visual alarm.

* **Visitor Badge Generator (`vbadge`)**:
  * Generates a printable visitor pass featuring visitor photo, visitor name, company, host employee name, visit date, badge number, and emergency safety guidelines.

* **Visitor Log & Audit Repository (`vlog`)**:
  * Searchable historical log of all completed and active facility visits.
  * Filter by date range, host name, visiting company, or purpose.
  * **One-Click CSV Export**: Exports audit-ready records for ISO certifications, safety audits, and factory regulatory inspections.

* **Visitor Settings (`vsettings`, `vatt`)**:
  * Configurable overstay warning thresholds, default badge numbering schemes, mandatory NDA/consent terms, and biometric gate device bindings.

---

## 5. REST API Specifications

The following table summarizes the primary HTTP REST endpoints powering One Radar:

| Domain | Method | Endpoint Path | Role Gate | Function & Payload |
| :--- | :--- | :--- | :--- | :--- |
| **System** | `GET` | `/health` | Public | Database connection check (`SELECT 1`). |
| **Auth** | `POST` | `/api/auth/login` | Public | Authenticates credentials; sets HttpOnly session cookie. |
| | `POST` | `/api/auth/logout` | Session | Revokes active session token in PostgreSQL. |
| | `GET` | `/api/auth/me` | Session | Returns current authenticated user and granted role. |
| **Collections** | `GET` | `/api/collections` | Session | Lists all registered collection names. |
| | `GET` | `/api/collections/{col}` | Policy | Retrieves all records in collection sorted by ID. |
| | `POST` | `/api/collections/{col}` | Policy | Creates or upserts a collection record. |
| | `GET` | `/api/collections/{col}/{id}` | Policy | Reads single record by ID. |
| | `PUT` | `/api/collections/{col}/{id}` | Policy | Replaces record; sets JSON `id` to route parameter. |
| | `PATCH` | `/api/collections/{col}/{id}`| Policy | Merges fields into existing record. |
| | `DELETE`| `/api/collections/{col}/{id}`| Policy | Removes single record. |
| **Files** | `POST` | `/api/files` | Session | Uploads binary attachment (up to 20MB); returns `{id}`. |
| | `GET` | `/api/files/{id}` | Session | Streams file binary with original MIME-type inline. |
| | `DELETE`| `/api/files/{id}` | Session | Deletes file attachment. |
| **Market Radar**| `GET` | `/api/market-radar/price-vs-china` | Session | Fetches international trade statistics & unit values. |
| | `GET` | `/api/market-radar/price-vs-china/trend` | Session | Fetches multi-period price trend line for HS code. |
| | `POST` | `/api/market-radar/price-vs-china/sync` | Admin | Triggers UN Comtrade data synchronization. |
| | `GET` | `/api/market-radar/buyer-price-benchmark`| Session | UN Comtrade buyer vs customs price benchmark. |
| **Finder** | `GET` | `/api/finder/suppliers` | Session | Chinese chemical suppliers search via Reevol API. |
| **FX Desk** | `GET` | `/api/fx/latest` | Session | Current USD→INR rate from ExchangeRate-API. |
| **AI Assistant**| `GET` | `/api/chat/status` | Session | LLM connectivity check. |
| | `POST` | `/api/chat` | Session | AI query execution with dynamic system snapshot. |

---

## 6. Verification, Testing & Quality Assurance

One Radar includes a multi-tiered test suite covering unit contract tests, mock adapter verifications, and live end-to-end integration scripts.

```mermaid
flowchart TD
    subgraph L1 ["Level 1: Route & Contract Tests"]
        T1["test_api_contract.py\nFastAPI endpoints, sessions, collections"]
        T2["test_comtrade.py\nFailover keys, rate limits, caching"]
        T3["test_reevol.py\nSupplier lookup, Chinese translations"]
    end

    subgraph L2 ["Level 2: Domain Logic & HRMS Suite"]
        T4["test_hrms_suite.py\n• HRM-01: PAN / IFSC / Aadhaar regex & masking\n• HRM-03: Attendance regularisation\n• HRM-04: Leave balance accounting\n• HRM-05: Indian CTC payroll calculations\n• ESS-01 to ESS-06: Employee self-service flows"]
    end

    subgraph L3 ["Level 3: Live End-to-End Integration"]
        T5["run_live_integration_tests.py\nLive PostgreSQL roundtrips, temporary collection CRUD"]
        T6["vitest / bun test\nFrontend store polling & optimistic state updates"]
    end

    L1 --> L2 --> L3
```

### 6.1 Test Execution Commands

1. **Backend Route & Contract Unit Tests**:
   ```bash
   cd backend
   pytest -v tests/test_api_contract.py
   pytest -v tests/test_comtrade.py
   pytest -v tests/test_reevol.py
   ```

2. **HRMS & My HR Statutory Validation Suite**:
   ```bash
   cd backend
   pytest -v tests/test_hrms_suite.py
   ```
   *Covers exact statutory checks: PAN regex validation, IFSC validation, Aadhaar last-4 digit masking, non-HR field redaction, leave deductions, and Indian payroll CTC breakdown calculations.*

3. **Frontend Adapter & Store Unit Tests**:
   ```bash
   cd frontend
   bun run test
   ```

4. **Live Containerized Smoke Test**:
   ```bash
   cd frontend
   ONE_RADAR_TEST_EMAIL=admin@example.com ONE_RADAR_TEST_PASSWORD='your-password' bun run test:live-integration
   ```

---

## 7. Deployment & Operations Guide

### 7.1 Local Development Environment

1. **Clone & Configure Environment**:
   ```bash
   cp .env.example .env
   # Ensure the following keys are populated in .env:
   # DATABASE_URL=postgresql://user:pass@localhost:5432/one_radar
   # GROQ_API_KEY=gsk_...
   # COMTRADE_PRIMARY_API_KEY=...
   # COMTRADE_SECONDARY_API_KEY=...
   # REEVOL_API_KEY=...
   # EXCHANGE_RATE_API_KEY=...
   ```

2. **Launch with Docker Compose**:
   ```bash
   docker compose up --build -d
   ```

3. **Access Services**:
   * Frontend Cockpit: `http://localhost:3014`
   * Backend REST API Health: `http://localhost:3015/health`
   * Interactive Swagger Documentation: `http://localhost:3015/docs`

### 7.2 Production Hardening Recommendations

1. **Reverse Proxy & HTTPS**:
   * Terminate SSL/TLS at Nginx or cloud load balancer.
   * Enforce `Strict-Transport-Security` (HSTS) headers.
   * Ensure session cookies use the `Secure` flag in production.
2. **Database Resilience**:
   * Deploy PostgreSQL with automated point-in-time recovery (PITR) backups.
   * Allocate dedicated SSD storage for the `postgres_data` volume.
3. **API Key Security**:
   * Never commit `.env` or external API keys to version control.
   * Rotate UN Comtrade, Reevol, Groq, and ExchangeRate keys periodically.

---

## 8. Summary Table: Phase 1 vs Phase 2 Scope

| Dimension | Phase 1 (Core Platform & External APIs) | Phase 2 (Operational & Human Capital Modules) |
| :--- | :--- | :--- |
| **Primary Scope** | Commercial operations, trade finance, pricing analytics, and external data feeds. | Workplace execution, human resource lifecycle, employee self-service, and front desk security. |
| **External APIs** | UN Comtrade, Reevol Supplier Directory, ExchangeRate-API, Groq / NVIDIA LLM. | Web camera capture hardware, WhatsApp messaging integration (`wa.me`), attendance devices. |
| **New Collections** | `orders`, `invoices`, `buyers`, `leads`, `chemlib`, `rmprices`, `forwards`, `coa`, `ledger`. | `work`, `projects`, `employees`, `attendance`, `attendance_regs`, `leaves`, `payruns`, `claims`, `visits`, `vsettings`. |
| **Key Screens Added** | Price vs China, Supplier Finder, Orders Desk, Invoicing, CFO MIS, Risk Dashboard, CRM Pipeline. | My To-dos, Team Board (Kanban/List), Workload, Projects, HRMS Master, My HR (ESS), Visitor Front Desk, Visitor Passes. |
| **Statutory Scope** | Customs declarations, HS code mapping, foreign currency conversions, trade finance. | Indian Income Tax / CTC calculations, PF, ESIC, Professional Tax, PAN & IFSC validations, Aadhaar security, facility evacuation logs. |

---
*End of Documentation — One Radar Platform Architectural & Functional Specification.*

