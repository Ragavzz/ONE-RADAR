# One Radar — Business Requirements Document (BRD)

Source analysed: `One Radar (7).html` (1,035,825 bytes, 3,826 lines) — a self-contained
single-file application. Embedded demo data lives in `<script type="application/json" id="demo">`
(line 569); all application logic is in the `<script>` block on lines 571–3825
(~289 functions, extracted reference in this analysis: `/tmp/opencode/one-radar-code.js`,
line *n* of that file = line *n + 570* of the HTML).

## 1. Purpose

One Radar is the shared AI-native workspace of **One Chemicals Pvt Ltd**, an Indian
specialty/industrial-chemicals export trading company. One workspace holds the buyer
master, products, plants, orders, invoices, double-entry books and every management
report, so any screen (or the built-in AI assistant) can act on the same records from
first enquiry to final cash settlement.

Business model encoded in the app:

- Buy from partner plants in India on **supplier credit**, sell to overseas buyers on
  **LC / ECGC / open account**, collect dollars, pay the plant first from the
  **collection account**, and book the remaining margin.
- Trade values are maintained in **USD**; costs and books in **INR**; every figure has a
  booking rate (₹/$) attached.

## 2. Actors and roles

| Role       | Definition in code                              | Access                                                                                             |
| ---------- | ----------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Admin      | `UI.session.role === "Admin"`                   | Everything, plus **Team & sign-in** (approve users, reset passwords), settings, "use this as reference FX" action |
| Finance    | Admin or Finance (`canFinance()`)              | All apps, plus finance-only apps: **Ledger** and **Finance MIS** (hidden otherwise)                 |
| Sales      | Any signed-in non-finance role                  | Market Radar, CRM, Trade Desk, Shipments, Invoices, Vendor Payments, Chem Engine, Admin logs        |
| Operations | Any signed-in non-finance role                  | Same as Sales in navigation; order-stage duties (QC, docs, shipment)                                |
| Anonymous  | No session (`UI.session == null`)               | `gate` login screen only; finance treated as visible (server session still required for data)       |

Authentication, self-sign-up, password rules and API permissions are server-side — see
[one-radar-technical.md](one-radar-technical.md).

## 3. Functional scope — the application suite

Defined by `const APPS` (code line 2138). Home plus ten apps:

| App            | Purpose                                            | Screens (navigation keys)                                                                                                                                     |
| -------------- | -------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Home**       | Launcher, AI command bar, alerts, recent activity  | `home`                                                                                                                                                        |
| **Market Radar** | Prices vs China, research, quoting              | Price vs China, Market intelligence, Find buyers & suppliers, Opportunities, Samples, Price calculator                                                          |
| **CRM**        | Leads → orders                                     | Pipeline, Buyers & credit, Sales analytics, Reports                                                                                                            |
| **Trade Desk** | Every export order, enquiry → cash                 | Dashboard, Orders, Collections & eBRC, LC & cover register, Products & plants                                                                                  |
| **Shipments**  | Container tracking                                 | Live tracker, All shipments                                                                                                                                    |
| **Invoices**   | Proforma / export / GST invoices                   | All invoices, New invoice, Order receivables                                                                                                                   |
| **Vendor Payments** | What is owed to plants/vendors                 | Dashboard, Payment schedule                                                                                                                                    |
| **Ledger** *(fin)* | Double-entry books                             | Journal, Chart of accounts, Trial balance, P&L and balance sheet, Bank & cash                                                                                  |
| **Finance MIS** *(fin)* | Management finance                        | CFO overview, Cash forecast, Early warnings, Profit & loss, Product margins, Budget & expenses, Working capital, Borrowings, Fixed assets & capex, FX desk ₹/$, Incentives & GST, Compliance & controls |
| **Chem Engine** | Chemistry knowledge base                           | Decode a chemical, Compare candidates, Curve fitting lab, Product builder, Chemical library                                                                     |
| **Admin**      | Governance                                          | Activity log, Settings, (Admin only) Team & sign-in                                                                                                            |

`invnew` (New invoice) is a direct action rather than a screen. Finance apps are filtered
with `appVisible = a => !a.fin || canFinance()`.

## 4. Functional requirements by area

### FR-1 Masters and setup
- **Settings**: company details (IEC, RCMC, GSTIN, LUT ARN), invoice prefix, reference
  FX rate + as-of date, margin floor, insurance/ECGC/finance %, CHA ₹/t, RoDTEP and
  drawback rates, realisation window (months), alert days, annual target ₹Cr, FY start,
  minimum cash ₹Lakh.
- **Products & plants**: product master (HS code, CAS, ex-works ₹/kg, packing, UN no.,
  grade/spec), plant master with **six diligence checks** (spare capacity, ISO/GMP,
  cost-competitive vs China, financial health, exclusive export rights, good export
  price) before a plant can be trusted for POs.
- **Buyers**: identity, country, credit score, ECGC limit, prior clean orders,
  sanctioned flag (sanctioned country ⇒ "do not trade" gate).
- **Bank accounts**, borrowings facilities, compliance calendar, budget heads,
  fixed-asset register, chemical library (292 demo records incl. supplier catalogue).

### FR-2 Market research
- Import-shipment data loaded from CSV (`tradedata`), searchable by HS code, product
  name or CAS (`findMatch`).
- **Price vs China**: our invoiced price vs China-origin and all-origin CIF averages,
  per product and per market, 12 months, with verdicts (`pcVerdict`).
- **Opportunities**: product × market price, margin, importer count, China share.
- **Market intelligence**: sourced facts, "Add to CRM" / "Add to buyers".
- **Samples**: courier, tracking, status, verdict; approved sample can seed an order.

### FR-3 Lead to quote
- CRM board (Lead 10% → Contacted 20% → Sample sent 35% → Quoted 50% → Negotiation 70%
  → Won 100% / Lost 0%), weighted pipeline, follow-up alerts, win rate.
- **Price calculator** and the order **Quote** stage produce the price build-up and
  quote margin vs the configured floor.

### FR-4 Order management (core)
- One order file with **13 stages** (see [workflow](one-radar-workflow-engine.md)),
  stage gates, skip flags for optional stages, activity log, attached files
  (PO, LC, COA, BL, eBRC — stored server-side via `POST /api/files`).
- Registers: orders list, receivables ageing, collections & eBRC, LC register,
  plant payables.

### FR-5 Invoicing and accounting
- Proforma / commercial / GST tax invoices; from-order or free-standing; live validation
  (`invChecks`) blocks issuing on red findings; PDF download; payments recorded per
  invoice.
- **Automatic accounting**: `derivedJournals()` posts order, invoice and cash events into
  the double-entry ledger; manual + AI-draft journals for everything else; trial balance,
  P&L and balance sheet, bank & cash view.

### FR-6 Finance MIS
- CFO overview, 13-week cash forecast (base/upside/downside), early-warning signals
  (raw material, margin, selling price, FX, freight, concentration, collections),
  monthly/quarterly P&L, product margins, budget vs actuals, working capital
  (DSO/DIO/DPO/CCC), borrowings & covenants, fixed assets with straight-line
  depreciation, FX desk (forwards, MTM, unhedged exposure), RoDTEP/drawback/IGST
  incentive tracking, compliance calendar.

### FR-7 Chem Engine
- Decode a chemical from name/formula/SMILES: molar mass, elemental composition, degree
  of unsaturation, functional groups, GHS hazards, UN/transport class, HS codes,
  vapour pressure estimates, market prices; restricted-substance screening (`RESTRICT`)
  blocks commercial use.
- Compare candidates (weighted 0–100 score), curve-fitting lab (least squares +
  Nelder–Mead), **Product builder** (custom grade or blend → cost, landed cost,
  suggested price, spec sheet, add to catalogue).

### FR-8 AI assistant
- Home command bar + per-app "Ask AI"; NVIDIA NIM chat proxy (key server-side); local
  rule-based tools (`chatParse`, `appsChatTools`, `chemChatTools`, `extChatTools`) for
  invoice drafting, journal proposals, invoice review and chemical decoding.

## 5. Business rules (enforced in the browser)

| ID    | Rule | Where |
| ----- | ---- | ----- |
| BR-01 | Quote margin must be ≥ Settings **margin floor** (default 10 %) or a written override reason is required | `gateCheck("quote")` |
| BR-02 | Sanctioned-country buyer ⇒ "do not trade" | `gateCheck("contract")` |
| BR-03 | Open account requires an approved ECGC buyer limit | `gateCheck("contract")` |
| BR-04 | ECGC cover must equal buyer limit ≥ order value + other open exposure | `gateCheck("security")`, `exposure()` |
| BR-05 | LC cover ≥ order value × (1 ± tolerance %); LC expiry/latest-shipment mandatory; LC text must be ticked "checked against PO" | `gateCheck("security")` |
| BR-06 | Batch must pass QC and plant COA received before shipping | `gateCheck("qc")` |
| BR-07 | Full export-document set required (LC-only / hazardous / EU extras conditionally) | `docsNeeded` in `calc()` |
| BR-08 | B/L date must not exceed the LC latest-shipment date | `gateCheck("shipment")` |
| BR-09 | Invoice value must not exceed LC amount + tolerance | `gateCheck("invoice")` |
| BR-10 | Presentation within `BL date + presDays` (default 21) and before LC expiry; discrepant docs need buyer waiver | `gateCheck("presentation")` |
| BR-11 | Collection completes only when outstanding ≤ $0.5 and every receipt carries eBRC/FIRC | `gateCheck("collection")` |
| BR-12 | Payment terms derive from buyer behaviour: sanctioned ⇒ never; ≥6 clean orders + ECGC ⇒ up to 90 days ECGC-insured; ≥3 clean ⇒ sight LC/CAD; score < 60 ⇒ confirmed LC only | `termFor()` |
| BR-13 | Invoices cannot be issued while any `bad` validation finding exists (buyer, line, rate, LUT/IEC/GSTIN, due date, FX, sanctions) | `invChecks()` |
| BR-14 | Journal drafts (human or AI) must balance Dr = Cr before approval | `vJournal()` |
| BR-15 | Policy KPI "unsecured exposure" must be zero (plant PO without payment security, or ECGC overrun, is flagged) | `totals()` |
| BR-16 | Realise export proceeds within Settings months (default 9) of invoice date | `calc().realiseBy` |
| BR-17 | Restricted substances (screening list) cannot be saved as sellable products | `screenChem()`, `bld-save` |

> **Important limitation:** all of the above execute only in the browser UI. The REST API
> stores generic JSON and does not enforce them (see *Business logic boundary* in
> [one-radar-technical.md](one-radar-technical.md)).

## 6. Data model

Collections (`const COLS`, code line 27) stored as `app_records(collection, id, data jsonb)`
on PostgreSQL; demo seed counts from the embedded JSON:

| Collection | Demo rows | Collection | Demo rows | Collection | Demo rows |
| ---------- | --------: | ---------- | --------: | ---------- | --------: |
| orders     | 31        | leads      | 11        | journals   | 2         |
| buyers     | 16        | intel      | 22        | coa        | 0         |
| products   | 4         | rmprices   | 10        | assets     | 10 (8 assets + 2 projects) |
| plants     | 4         | news       | 12        | forwards   | 2         |
| markets    | 10        | invoices   | 3         | samples    | 3         |
| chemlib    | 292       | accounts   | 3         | ledger     | 20        |
| tradedata  | 1 (shipment rows) | compliance | 14   | facilities | 2         |

UI preferences (`oc-view`, `oc-cur`) use `localStorage`; business data never does.

## 7. Non-functional requirements

- **Deployment**: React 19 + TanStack Start app (`src/`) served by the host Vite server
  (dev port 3000 → host `127.0.0.1:3014`); FastAPI on 3001 → `127.0.0.1:3015`; Docker
  Compose three-service stack. `public/one-radar.html` is the seed-data source only —
  no iframe (see [one-radar-technical.md](one-radar-technical.md)).
- **Synchronisation**: `postgresAdapter()` polls every declared collection every 2 s
  (no push, no pagination) — large collections increase load.
- **Currency/localisation**: en-IN number formatting, ₹/$ dual display switch,
  amount-in-words on invoices.
- **Security**: HttpOnly SameSite=Strict session cookie, PBKDF2 password hashing,
  collection-level API permissions; must run behind HTTPS in production.
- **Availability of chemistry tooling**: RDKit loaded lazily from jsDelivr CDN
  (version `2025.3.4-1.0.0`); decoding degrades gracefully offline.

## 8. Out of scope / known gaps

1. Server-side enforcement of BR-01…BR-17 (API accepts any JSON).
2. No push synchronisation, pagination or server-side filtering of collections.
3. Fixed assets are register-only — depreciation is **not** posted to the ledger.
4. Tax line in the P&L is an estimate (`TAX_RATE = 25.17 %` on cumulative profit), not a
   statutory computation.
5. Shipment carrier APIs: positions are illustrative/demo data.
6. Email delivery (signup approval, password recovery) is admin-mediated, no SMTP.
7. Specialist AI features from the earlier Claude host integration are not part of the
   NVIDIA chatbot path.

## 9. Acceptance reference

The stage-level acceptance checklist (edge cases, reported issues) is maintained in
[one-radar-workflow.md](one-radar-workflow.md); process flows derived from this HTML file
are in [one-radar-workflow-engine.md](one-radar-workflow-engine.md); every formula quoted
above is specified in [one-radar-calculations.md](one-radar-calculations.md).
