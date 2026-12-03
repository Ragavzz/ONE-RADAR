# One Radar

**One Radar** is an integrated enterprise operations, trade intelligence, and human capital platform engineered for chemical trading, manufacturing, international commerce, and internal organizational workflows.

It unifies commercial deal-making, international customs benchmarking, supplier discovery, trade finance, accounting MIS, work orchestration, Indian-compliant HRMS & payroll, employee self-service, and facility visitor management into a single cockpit.

---

## Key Capabilities

### Commercial, Trade & Financial Operations
- **Sales & Orders Desk**: End-to-end order pipeline (`orders`), shipment and Bill of Lading (BL) tracking, and stage progression (`Proforma` -> `Order Placed` -> `Production` -> `Shipped` -> `Custom Cleared` -> `Delivered`).
- **Invoicing & Cash Flow**: Invoice management (`invoices`), payment schedules, receivables aging, and credit limit tracking.
- **Counterparty & Credit Risk**: Buyer/counterparty directory (`buyers`), credit scores, ECGC cover monitoring, bank guarantees, and risk flags.
- **Trade Finance & FX Hedging**: Bill discounting, TReDS register (`treds`), Letter of Credit (LC) tracking, and forward contract hedging (`forwards`, `hedgeset`).
- **CFO & Finance MIS**: Chart of Accounts (`coa`), General Ledger (`ledger`), Journal entries (`journals`), fixed assets, P&L reporting, and cash forecasting.
- **CRM & Pipeline**: Leads (`leads`), client accounts (`accounts`), contacts (`contacts`), and pipeline tracking.
- **Chemical Intelligence & Costing**: Chemical library (`chemlib`), raw material price logs (`rmprices`), experiment curves (`experiments`), and product costing sheets (`costings`).

### External Trade Intelligence & AI Copilot
- **Market Radar (Price vs. China)**: Powered by the **UN Comtrade API** with dual-key failover (`COMTRADE_PRIMARY_API_KEY` / `COMTRADE_SECONDARY_API_KEY`), PostgreSQL trade caching (`comtrade_trades`), HS code trend series, and unit value (`$/MT`) customs benchmarking.
- **Supplier Finder**: Powered by the **Reevol Supplier Directory API** (`REEVOL_API_KEY`) for Chinese chemical manufacturer discovery, verification status, and English city/province normalization.
- **Live Spot FX Engine**: Real-time currency conversion (`USD`, `INR`, `EUR`, `CNY`) via **ExchangeRate-API** with 1-hour in-memory caching and fallback handling.
- **Executive AI Assistant**: Context-aware LLM copilot via **Groq** or **NVIDIA NIM** (`openai/gpt-oss-120b` by default) grounded on live system snapshots.

### Workplace, HRMS & Facility Security
- **Work & Todos**: Personal smart-syntax to-dos (`@assignee`, `#project`, `!priority`), Kanban/list Team Board, capacity Workload balancing, and Projects tracking.
- **HRMS Master**: Employee master with Indian statutory validation & masking (PAN, IFSC, Aadhaar last-4 masking), KYC document vault (`app_files` `BYTEA`), biometric/shift attendance & regularisation, leave balance engine, Indian CTC payroll runs (Basic, HRA, PF, ESIC, PT, TDS), and expense claims.
- **My HR (Employee Self-Service)**: 1-click web punch in/out, downloadable payslips, leave/attendance requests, personal documents, expense claims, and manager approvals.
- **Visitor Logs & Front Desk**: Reception kiosk mode, pre-registration 6-digit PIN & WhatsApp (`wa.me`) invites, browser webcam badge photo capture, printable passes, overstay alerts, fire-drill on-site roster, and CSV audit export.

---

## Architecture & Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Frontend** | React 19, TypeScript, Vite, Tailwind CSS 4, Radix UI, TanStack Router & Query, Recharts |
| **Backend** | Python 3.12, FastAPI, Uvicorn, `psycopg` 3 (`psycopg_pool`) |
| **Database** | PostgreSQL 17 (JSONB collection store `app_records` + relational tables for Comtrade, binary `app_files`, `app_sessions`, and `app_audit_log`) |
| **Security** | PBKDF2-HMAC-SHA256 password hashing, `HttpOnly` `SameSite=Strict` session cookies, collection-level RBAC policies, sliding-window IP rate limiting, mutating request audit middleware |
| **Infrastructure** | Docker & Docker Compose, Nginx, Caddy, Cloudflare Tunnel (`cloudflared`), Jenkins CI/CD |

---

## Repository Structure

```text
One-Radar/
├── backend/                     # FastAPI REST API & PostgreSQL data layer
│   ├── core/                    # DB pool, security, audit middleware, rate limiting, Comtrade/Reevol/mailer
│   ├── models/                  # Collection schemas and RBAC storage policies
│   ├── routers/                 # Modular FastAPI route handlers
│   ├── tests/                   # Pytest unit, contract, HRMS, Comtrade, and integration tests
│   ├── config.py                # Environment-driven configuration
│   ├── main.py                  # FastAPI application factory
│   ├── Dockerfile               # Hardened non-root multi-stage Python 3.12 image
│   └── requirements.txt         # Python dependencies
├── frontend/                    # Web UI (React SPA + local Node proxy server)
│   ├── public/                  # Static assets and production app shell (one-radar.html)
│   ├── scripts/                 # Release & live integration verification scripts
│   ├── archive/                 # Historical prototype builds
│   ├── index.html               # Active frontend entry point
│   ├── server.js                # Zero-dependency local dev & /api proxy server
│   ├── package.json             # Frontend dependencies & scripts
│   ├── vite.config.ts           # Vite configuration
│   └── Dockerfile               # Nginx-based production static image
├── deploy/                      # Production VM orchestration (Cloudflare Tunnel -> Caddy -> Nginx -> App/API/DB)
│   ├── caddy/                   # Caddy edge proxy config
│   ├── db-init/                 # PostgreSQL initialization scripts
│   ├── nginx/                   # Hardened Nginx reverse proxy config
│   ├── docker-compose.yml       # Production multi-container compose stack
│   └── .env.example             # Production environment template
├── docs/                        # Architecture, BRD, API, Comtrade, Finder, and DR documentation
├── scripts/                     # Operational utilities (e.g., backup-db.sh)
├── compose.yaml                 # Local/dev Docker Compose stack (UI :3014, API :3015, PostgreSQL, Nginx)
├── Dockerfile                   # Root multi-target dev Dockerfile (Bun frontend + Python API)
├── nginx.conf                   # Standalone Nginx TLS reverse proxy config
├── Jenkinsfile                  # CI/CD build, test, and VM deployment pipeline
├── .env.example                 # Environment variable template
├── start.bat / start.ps1        # Windows one-click local launcher (PostgreSQL :5433, UI :3000, API :3001)
└── stop.bat / stop.ps1          # Windows local services stop scripts
```

---

## Getting Started

### 1. Configure Environment Variables

Copy the template and populate your secrets and API keys (never commit `.env`):

```sh
cp .env.example .env
```

Key configuration groups in [`.env.example`](.env.example):
- **Database**: `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `DATABASE_URL`
- **AI Assistant**: `GROQ_API_KEY` / `GROQ_MODEL`, `NVIDIA_API_KEY` / `NVIDIA_MODEL`
- **Trade & Market APIs**: `COMTRADE_PRIMARY_API_KEY`, `COMTRADE_SECONDARY_API_KEY`, `UN_COMTRADE_API_KEY`, `REEVOL_API_KEY`, `EXCHANGE_RATE_API_KEY`
- **Rate Limiting & Runtime**: `ENVIRONMENT`, `PORT`, `RATE_LIMIT_ENABLED`, `RATE_LIMIT_READS_PER_MIN`, `RATE_LIMIT_WRITES_PER_MIN`, `RATE_LIMIT_AUTH_PER_MIN`
- **Outbound Mail (Optional)**: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TLS`
- **Production Ingress**: `CLOUDFLARE_TUNNEL_TOKEN`, `ONE_RADAR_DOMAIN`

---

### 2. Run Locally with Docker Compose

```sh
docker compose up --build -d
```

- **Web UI**: [http://localhost:3014](http://localhost:3014)
- **FastAPI Backend**: [http://localhost:3015](http://localhost:3015)
- **Swagger / OpenAPI Docs**: [http://localhost:3015/docs](http://localhost:3015/docs)
- **Health Check**: [http://localhost:3015/health](http://localhost:3015/health)

Stop containers with `docker compose down` (add `-v` to also remove the PostgreSQL volume).

---

### 3. Run Locally on Windows (Without Docker)

Prerequisites: Python 3.11+, Node.js, and PostgreSQL 18 (or installed under `C:\Program Files\PostgreSQL\`).

```bat
start.bat
```

This initializes a local PostgreSQL cluster on port `5433` (if absent), launches the Node frontend proxy on [http://localhost:3000](http://localhost:3000), and starts the FastAPI backend on `http://127.0.0.1:3001`. Run `stop.bat` to stop all local processes.

---

### 4. Production Deployment

Production orchestration lives in [`deploy/docker-compose.yml`](deploy/docker-compose.yml) and routes traffic through:

`Cloudflare (HTTPS) -> cloudflared -> Caddy (:80) -> Nginx (:8080) -> Frontend & FastAPI Backend -> PostgreSQL`

```sh
cd deploy
cp .env.example .env
# Edit .env with production secrets
docker compose up -d
```

Automated builds, test execution, Docker Hub image pushes, and SSH VM deployments are defined in [`Jenkinsfile`](Jenkinsfile).

---

## Testing

### Backend Test Suite

```sh
cd backend
pip install -r requirements.txt -r requirements-test.txt
pytest
```

Includes contract tests (`test_api_contract.py`), UN Comtrade failover & calculation tests (`test_comtrade.py`), Reevol supplier lookup tests (`test_reevol.py`), HRMS/statutory validation tests (`test_hrms_suite.py`, `test_payslips_suite.py`), Work & Todos tests (`test_work_suite.py`), and AI retrieval tests (`test_chat_endpoint.py`, `test_chat_retrieval.py`).

### Frontend Tests

```sh
cd frontend
npm install
npm test
```

---

## Documentation

Detailed specifications and operational guides are available in [`docs/`](docs/):

- [Complete End-to-End Project Documentation](docs/ONE_RADAR_PROJECT_DOCUMENTATION.md)
- [Business Requirements Document (BRD)](docs/one-radar-brd.md)
- [Technical Specification](docs/one-radar-technical.md)
- [Architecture Audit](docs/architecture-audit.md)
- [UN Comtrade — Price vs. China Integration](docs/comtrade-price-vs-china.md)
- [Reevol Supplier Directory Integration](docs/finder-supplier-directory.md)
- [Dataflow & Workflow Specifications](docs/one-radar-dataflow.md)
- [Calculations & Formula Cheatsheet](docs/one-radar-calculations.md)
- [BCP & Disaster Recovery Plan](docs/BCP_DISASTER_RECOVERY.md)
- [Third-Party Integrations Register](docs/THIRD_PARTY_INTEGRATIONS_REGISTER.md)
