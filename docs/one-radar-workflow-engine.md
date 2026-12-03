# One Radar — Workflow document (as implemented in `One Radar (7).html`)

Code-accurate process description extracted from the single-file application
(script block, HTML lines 571–3825). Line references below point to that script
(*file line n* = *HTML line n + 570*). The React frontend in `src/` ports this logic
verbatim (`src/lib/one-radar/*`), so the flows below apply to both implementations.
The acceptance/edge-case checklist lives in
[one-radar-workflow.md](one-radar-workflow.md).

## 1. End-to-end flow

```mermaid
flowchart LR
  A[Masters: settings,<br/>products, plants, buyers] --> B[Research:<br/>shipments, Price vs China,<br/>intelligence, samples]
  B --> C[CRM: lead → sample<br/>→ quote]
  C --> D[Order file: 13 stages<br/>Enquiry → Settlement]
  D --> E[Invoice<br/>+ validation]
  E --> F[Bank presentation,<br/>finance, collection]
  F --> G[Settlement:<br/>plant paid first,<br/>margin booked]
  G --> H[Derived journals →<br/>TB, P&L, cash, MIS]
  H --> I[Incentives,<br/>compliance, reporting]
```

Every stage completion writes an `o.done[key] = date` marker (or `o.skip[key]` for
optional stages); `curStage()` = first not-done, not-skipped index drives order status,
dashboards and gates (code lines 111–139).

## 2. Stage 0 — Setup and masters

| Screen | Inputs | Feeds | Gate / check |
| ------ | ------ | ----- | ------------ |
| Admin → Settings | company, IEC/RCMC/GSTIN/LUT, inv prefix, reference FX, margin floor, ins/ECGC/fin %, CHA ₹/t, RoDTEP/drawback %, realise months, alert days, FY start, min cash | all calculators and defaults | Missing LUT/IEC/GSTIN surfaces as invoice warnings |
| Trade Desk → Products & plants | product master (HS, CAS, ex-works ₹/kg, grade, packing, UN) + six diligence checks per plant | price build-up, product builder, payables | Plant diligence incomplete ⇒ should not receive PO |
| CRM → Buyers & credit | country, score, ECGC limit, prior clean orders, sanctioned flag | `termFor()` payment-term policy, ECGC exposure gate | Sanctioned buyer blocks Contract stage |

## 3. Stage 1 — Market research (Market Radar)

1. **Find buyers & suppliers** — import shipment CSV → `tradedata`; search by HS,
   name or CAS (`findMatch`, line 815).
2. **Price vs China** — `priceComp()` (line 1469) compares our invoiced/quoted price with
   China-origin and all-origin CIF averages per product/market, 12 months; verdict from
   `pcVerdict()` (>10 % above China = sell on quality; below = raise price).
3. **Market intelligence** — sourced records; *Add to CRM* creates/links a lead.
4. **Opportunities** — product × market price, estimated margin, importer count,
   China share.
5. **Samples** — send/track/verdict; an approved sample can start an order.

## 4. Stage 2 — Lead to quote (CRM + calculator)

- Pipeline stages with probabilities (Lead 10 → … → Won 100 / Lost 0); weighted
  pipeline = Σ value × prob (line 1528). Follow-up due/overdue alerts (`crmAlerts`).
- **Price calculator / Quote stage** — enter plant cost, CIF target, freight, undercut,
  order size → price build-up and quote margin vs floor (`buildup`, line 381).
- Won lead → buyer + order in one action (`lead-open` / `new-order`).

## 5. Stage 3 — The 13-stage order file (Trade Desk → Orders)

`const STAGES` (code lines 7–21). **Bold** = hard gate (`gate:1`); *italic* = optional
(`finance`), can be skipped.

1. **Enquiry** — RFQ date, qty, target price, incoterm, POD, packing, IMDG class/UN.
2. **Quote** — price, rate, freight, CHA/ins/ECGC/fin %, validity; margin ≥ floor or
   override reason (BR-01).
3. **Contract / PO** — buyer PO, payment term, credit days; sanctions + ECGC checks.
4. **Payment secured** *(gate)* — LC/ECGC type, amount, expiry, latest shipment,
   presentation days, tolerance, "LC text checked" tick.
5. **Plant PO** — our PO no., ₹/kg, supplier credit days, GST % → creates plant payable
   and `plantDue` date.
6. **Batch QC** *(gate)* — batch, lab, result = Pass, plant COA received.
7. **Export documents** *(gate)* — checklist from `DOCS` + conditional extras
   (Beneficiary certificate if LC, DG declaration if hazardous, REACH/OR letter if EU
   destination).
8. **Shipped** — shipping bill, B/L + on-board date, vessel/container, actual
   freight/insurance/ECGC/CHA costs in ₹.
9. **Invoice raised** — inv no./date, invoiced qty × rate, booking FX, GST mode
   (LUT vs IGST refund).
10. **Docs to bank** *(gate)* — presentation date ≤ BL + presDays and ≤ LC expiry;
    bank status Accepted/Discrepant/Refused; waiver required for discrepant.
11. **Finance** *(optional)* — discounting / factoring / PCFC advance and cost.
12. **Collected** *(gate)* — receipts list: date, amount, charges, realised rate, eBRC
    ref; completes only when outstanding ≤ $0.5.
13. **Settled** — plant paid (₹, date, UTR), finance repaid → margin booked, order
    `done.settlement = true`.

Navigation lock: a stage cannot be completed while an earlier non-skipped stage is
incomplete (`gateCheck`, line 113, check #2). Completed steps can be *Reopened*;
optional steps can be *Skipped* ("Not financed, skip").

### Order screens

Order detail (`vOrder`, line 300) shows: summary strip (value, price, quoted vs actual
margin, booking rate, term, security, invoice, outstanding+due), the stage rail,
stage card + hints, invoice document, incentives panel, order P&L, waterfall
(collection step onwards), files panel and the activity log.

## 6. Stage 4 — Invoicing (Invoices app)

- **From an order** (`invFromOrder`) or **New invoice** (free). Types: proforma /
  commercial / tax (GST). Live form (`invLive`, line 2333) auto-fills buyer, term days,
  due date, FX and previews the PDF.
- `invChecks()` (line 2302) runs while typing: red findings block the **Issue** button.
- Issued invoices post automatically to the ledger (`derivedJournals`, "invoice" source).
- Payments recorded against an invoice clear receivables and generate FX gain/loss.
- **Order receivables** register shows due date, realise-by, ageing, status
  (Issued/Part paid/Overdue/Paid).

## 7. Stage 5 — Bank presentation, finance, collection

- **Docs to bank** → status; discrepant needs waiver; refused blocks closing.
- **Finance** (optional) → advance ₹, rate, cost → cash-in and interest postings.
- **Collections & eBRC** — receipt entry (amount, charges, realised ₹/$, forward link,
  eBRC/FIRC) → updates invoice balance, ageing, FX gain, ledger and cash; eBRC mandatory
  to clear the stage gate.
- **FX desk** — forwards booked against orders/pool; `fwdUsed()` consumes USD amounts;
  MTM = balance × (forward rate − spot).

## 8. Stage 6 — Vendor payments and journal

- **Vendor Payments** dashboard: open bills by week (funded vs not), ageing, suggested
  7-day payment run that warns if cash falls below the minimum; KPIs for on-time rate
  and days-to-pay (`vendorStats`, line 2850).
- **Plant payables** register derives from plant POs (`plantDue` = B/L or dispatch +
  credit days).
- **Ledger → Journal**: manual entries and AI-draft entries (must balance) alongside the
  automatic derived journals; Trial balance, P&L/BS and Bank & cash views read the same
  `balances()`.

## 9. Stage 7 — Settlement and incentives

- **Settlement** stage records plant payment + finance repayment; the
  **collection-account waterfall** (line 425) shows: buyer pays (net) → 1 plant →
  2 freight/CHA/insurance/ECGC → 3 finance/LC/testing → 4 margin (incl. incentives).
- **Incentives & GST** panel: FOB value from the invoice, default claim =
  FOB ₹ × (RoDTEP% + drawback%); status Not claimed → Claimed → Received; IGST refund
  tracking when invoiced with IGST.

## 10. Stage 8 — Period reporting and controls (Finance MIS)

| View | Built from |
| ---- | ---------- |
| CFO overview / KPIs | `totals()` + `kpiBlock()`: pipeline, booked, invoiced, receivables, plant due, realised margin, unsecured exposure, open orders |
| P&L (monthly/quarterly) | `plDetail()` — orders by invoice month + expense ledger; tax estimate 25.17 % on cumulative profit |
| Product margins | `productMargins()` — gross margin per product/month vs floor |
| Cash forecast | `cashForecast()` — 13 weeks × 3 scenarios from due dates + burn |
| Early warnings | `signals()` — raw material, margin pass-through, selling price, FX, freight, concentration, collections |
| Working capital | `workingCapital()` — DSO/DIO/DPO/CCC over rolling 90 days |
| Budget & expenses | `budgetActuals()` vs heads; ≥90 % warns, >100 % critical |
| Borrowings | facility utilisation >85 %, renewal ≤30 days alerts |
| Fixed assets | `assetDep()` straight-line register (not posted to ledger) |
| Compliance | overdue/≤7-day alerts (`finAlerts`) |
| Alerts everywhere | `alerts()` (order deadlines, days ≤ Settings.alertDays = 15) |

## 11. Cross-cutting flows

- **Activity & audit** — every stage change appends to `o.events`; Admin → Activity log.
- **Files** — PO/LC/COA/BL/eBRC scans stored via `POST /api/files`, shown per order.
- **AI assistant** — home command bar and per-app "Ask AI"; tools can draft invoices,
  propose journal entries, review invoices, decode chemicals; snapshots of data are sent
  with chat requests (see technical doc for the data-exposure note).
- **Currency switch** — the ₹/$/both toggle changes every money display; calculations
  themselves are unaffected.
- **Login gate** — `#gate` login screen before the workspace loads; sign-out clears the
  session.

## 12. Roles in the workflow

| Step | Sales | Operations | Finance | Admin |
| ---- | :---: | :--------: | :-----: | :---: |
| Research, CRM, samples, quotes | ✔ | ✔ | ✔ | ✔ |
| Order stages incl. security, QC, docs, shipment | ✔ | ✔ | ✔ | ✔ |
| Invoice issue + collection | ✔ | ✔ | ✔ | ✔ |
| Ledger, Finance MIS, FX, incentives | — | — | ✔ | ✔ |
| Settings, Team & sign-in, activity log | log only | log only | settings | ✔ |
| "Use ₹x.xx as reference rate" action | — | — | — | ✔ |
