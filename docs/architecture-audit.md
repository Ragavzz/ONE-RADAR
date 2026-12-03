# One Radar architecture audit

**Status (superseded):** the migration proposed in this audit has since been completed —
the UI is now a React/TanStack Start application (`src/routes/_app.*.tsx`,
`src/components/one-radar/`, `src/lib/one-radar/`) with no iframe. This document is kept
as the historical Phase 1 record; see [one-radar-technical.md](one-radar-technical.md)
for the current architecture.

**Scope:** Phase 1 audit only. No page migration or large implementation changes have been made.

## Executive findings

- The visible One Radar application is a single HTML application in `public/one-radar.html` (about 4,200 lines). The only TanStack route, `/`, renders that file in an iframe. Page navigation inside One Radar changes an in-memory `UI.view`; those pages are not separate browser routes.
- There are 51 view-state keys mapped to 50 renderer functions. `invoices` and `invnew` share the same renderer; `order`, `inv`, and `acct` are detail states. The app has 46 fixed navigation destinations across its modules, plus Home and the Admin-only Team page.
- The project already includes a React/TypeScript component library under `src/components/ui`, but the current One Radar UI does not use it. Its pages are manually composed HTML strings and inline handlers in `public/one-radar.html`.
- The active data service is a FastAPI REST API backed by PostgreSQL JSONB records. Startup imports illustrative records from the embedded demo data into empty collections once. Sign-in sessions and collection-level role checks are enforced by the API; some UI role visibility checks remain client-side for navigation.
- Several old or host-specific integrations remain referenced in the HTML. In the current Docker boot path, database access uses PostgreSQL, the AI capability stays behind `window.claude` (replaced by the API chat proxy), and the `userCap` profile lookup, `assets` file storage, and `downloads` export capabilities are wired to the same-origin API in boot.

## Application structure and routes

### Host application

| Area | Current implementation |
| --- | --- |
| Router | TanStack Start with one route, `/`, in `src/routes/index.tsx` |
| Visible application | `<iframe src="/one-radar.html">`; nearly all navigation, state, markup, styles, and business rules live in the iframe document |
| Root shell | `src/routes/__root.tsx`; metadata, stylesheet, favicon, error UI, query provider |
| UI primitives | 46 shadcn/Radix-style components in `src/components/ui`; currently not used by the iframe application |
| Global styling | `src/styles.css` styles the React host, not the detailed One Radar pages |
| Generated route tree | `src/routeTree.gen.ts` |
| Backend | `backend/main.py`, FastAPI with synchronous psycopg calls |
| Local runtime | `compose.yaml` runs app, API, and PostgreSQL; `Dockerfile` has separate app and API stages |

There are no nested TanStack routes today. Preserving the current URL means preserving `/`; individual screens currently have no bookmarkable URL of their own.

### Navigation/page inventory

The navigation is built from `APPS`/`appNav()` and rendered by `renderNavApps()`. A legacy `NAV` structure and unreachable renderer code remain in the file.

| Module | Pages / navigation destinations |
| --- | --- |
| Home | Home dashboard / app launcher |
| Market Radar | Price vs China; Market intelligence; Find buyers & suppliers; Opportunities; Samples; Price calculator |
| CRM | Pipeline; Buyers & credit; Sales analytics; Reports |
| Trade Desk | Dashboard; Orders; Collections & eBRC; LC & cover register; Products & plants |
| Shipments | Live tracker; All shipments |
| Invoices | All invoices; New invoice; Order receivables |
| Vendor Payments | Dashboard; Payment schedule |
| Ledger | Journal; Chart of accounts; Trial balance; P&L and balance sheet; Bank & cash |
| Finance MIS | CFO overview; Cash forecast; Early warnings; Profit & loss; Product margins; Budget & expenses; Working capital; Borrowings; Fixed assets & capex; FX desk; Incentives & GST; Compliance & controls |
| Chem Engine | Decode a chemical; Compare candidates; Curve fitting lab; Product builder; Chemical library |
| Admin | Activity log; Settings; Team & sign-in (visible to Admin only) |

In addition to those navigation entries, the UI has detail states for an order, an invoice, and an account ledger. The 13 order workflow stages are Enquiry, Quote, Contract / PO, Payment security, Plant PO, QC, Export documents, Shipment, Invoice, Bank presentation, Finance, Collection, and Settlement.

### Nested tabs, filters, and selectors

These are the explicit page-level tabs or view selectors found in the current HTML. Many other pages have page-specific form selectors rather than tabs.

| Page | Tabs / view controls |
| --- | --- |
| Global shell | Currency display: ₹ + $, ₹ only, $ only; collapsible module sections; light/dark theme |
| Orders | Search; Open, All, Closed, Cancelled, and each workflow stage |
| Order detail | 13 workflow stage selectors, with gates, completed, skipped, and current states |
| CRM Pipeline | Board / List; lead search |
| Invoices | All, Drafts, Open, Overdue, Paid, Cancelled; invoice detail/edit state |
| Collections & eBRC | All, Allocated, Unallocated via a status selector; receipt search |
| Shipments list | All, At sea, Arrived, Awaiting dispatch |
| Live shipment tracker | Select shipment; Suez / Cape route toggle; map zoom-to-route / world control |
| Journal | All, Invoices, Trade desk, Bank & cash, Manual; search; Show more (incremental row limit) |
| Early warnings | All, Risks, Positive, Watch |
| Reports | Group by Month, Buyer, Product, Country |
| Profit & loss | Monthly / Quarterly |
| Compliance | Open items, All items, or a compliance type |
| Buyer/supplier finder | Product/HS suggestions; Last 12 months, Last 24 months, All data; selectable buyer result |
| Chemical comparison | Up to six candidates; rank by Balanced, Safest, Lowest cost, Fastest evaporating, Slowest evaporating; X/Y property and curve model selectors |
| Curve fitting | Example selection, model selection, point exclusion/refit, saved experiment log |
| Chemical library | Search/category controls and chemical detail/editor states |

Other screens have dedicated selectors for dates, currency, invoice type/status, forecast horizon, product, account, and business categories. They are implemented locally inside each renderer, not through a shared tabs/filter API.

## Shared UI patterns and current reuse

### Reusable pieces already present

- `P1()` and `G2()` arrange chart panels and grids; `chart()` plus `drawCharts()` implement custom SVG charts and interactions.
- `modal()` is a generic modal host, although individual forms and their save logic are supplied as custom HTML/callbacks.
- `toast()` provides transient notifications; `alertList()` renders a shared alert list.
- `appHead()`, `renderNavApps()`, `orderRow()`, shared KPI/chart helpers, currency/formatting helpers, and CSS utility classes provide some reuse.
- The React `src/components/ui` directory already contains buttons, cards, tabs, tables, forms, dialog/alert dialog, pagination, charts, skeletons, and other primitives. They are not wired into the legacy application.

### Common patterns currently duplicated or inconsistent

- Page headers, breadcrumbs, KPI markup, panel headings, tables, filters, empty rows, and action groups are manually repeated in page template strings.
- Tables independently define filtering, ordering, row actions, empty states, and limits. There is no shared typed table configuration, sortable-column state, or reusable paginator. Some pages use hard-coded truncation; the journal has its own “Show more” behavior.
- Forms use custom HTML per workflow and a document-level submit handler. Validation is mostly native attributes plus page-specific validation callbacks; there is no common schema/type layer.
- Multiple style blocks and appended “refresh” sections override earlier styles in the same HTML document. A large number of inline `style` attributes make theme/layout changes hard to reason about.
- App navigation is declared twice (`APPS` is active, `NAV` is legacy), creating a drift risk.
- Event handling is centralized through large document-level `click`, `submit`, `input`, and `change` listeners. Business actions and rendering are tightly coupled.

## Data, APIs, auth, and existing functionality

### Real persistence

- The browser adapter polls same-origin `/api/collections/...` paths every two seconds through the app proxy. Each collection is fetched as a full list; a separate request reads `settings/main`.
- `backend/main.py` exposes health and generic collection/record CRUD endpoints. PostgreSQL stores `{collection, id, data JSONB, updated_at}` in `app_records`; `app_meta` tracks one-time demo seeding.
- The FastAPI API accepts collection names matching a basic identifier pattern. CRUD requires a server-issued session; finance collections and user administration have server-side role checks. CORS is disabled and the browser uses the app's same-origin proxy.
- Writes from the UI's `save()` and `remove()` helpers go through the REST API. The UI uses polling snapshots to replace in-memory collection state.

### Demo/mock and external integrations

- `public/one-radar.html` embeds a large `<script id="demo">` JSON object (21 collections). It includes illustrative records explicitly marked with `example: true`.
- On first API startup, bundled illustrative records are inserted only into empty collections. Startup writes a marker, so seed is one-time. Existing records in non-empty collections are preserved.
- Some view helpers still fall back directly to embedded demo data when PostgreSQL collections are empty (notably shipment datasets, market intelligence, raw-material prices/news, and chemical library). These fallbacks can make a screen show data that was not fetched from the API.
- Startup used to reference host capabilities via `window.claude.use(...)`; the current PostgreSQL boot path initializes them against the same-origin API. `userCap.profiles` calls `POST /api/users/profiles` (activity-log author names), `assets.upload/delete` call `POST`/`DELETE /api/files` (order attachments stored in PostgreSQL), and `downloads.save` persists browser-generated CSV/PDF blobs with an anchor download. `sampleFn` (AI research helpers) remains uninitialized; the chat widget uses the API chat proxy instead.
- Theme, currency preference, selected page, and collapsed navigation state use `localStorage`. The API manages authenticated sessions in HttpOnly cookies; business records are stored in PostgreSQL.

### Authentication and permissions limitation

The sign-in/team UI stores user records in the same generic collection; the API strips password hashes from responses and issues HttpOnly database-backed sessions. Finance/Admin page visibility is checked in the browser and relevant collection permissions are also checked by FastAPI. The server's permissions are collection-level; fields inside shared records are not separately filtered.

## Proposed reusable architecture

Keep React, TypeScript, TanStack Router, the existing styling setup, FastAPI, and PostgreSQL. Gradually move UI ownership from the iframe into route-level React pages. Use shared foundations where behaviors match, while retaining specialist pages such as the 13-stage order file, chemical lab, map tracker, and invoice editor.

```text
src/
  app/
    AppShell.tsx
    navigation.ts
    routeTree.ts
  components/
    layout/        Sidebar, Topbar, Breadcrumbs, PageHeader
    data/          DataTable, FilterBar, Pagination, EmptyState, LoadingState
    metrics/       KpiCard, KpiGrid
    charts/        ChartPanel, existing chart wrappers
    forms/         Field, FormSection, validation adapters
    feedback/      ConfirmDialog, notifications, ErrorState
  features/
    orders/        routes, OrderWorkflow, order-specific forms and rules
    invoices/      routes, invoice editor and preview
    crm/           routes, pipeline board/list
    finance/       routes, financial statements and MIS
    shipments/     routes, map and shipment-specific controls
    chemistry/     routes, comparison, fitting, library and builder
    ...
  lib/
    api/           typed REST client, error mapping
    permissions/   role/capability checks
    schemas/       shared request/form schemas
```

Each route should compose a typed page configuration (title, source/query, columns, filters, actions, and capability requirements) only when the interaction model is truly shared. Unique workflows keep feature-owned layouts. Shared data tables should support explicit columns, sorting, row actions, empty/loading/error states, and pagination; backend pagination should be added before applying it to large collections.

## Incremental migration proposal

1. **Foundation:** Add a typed REST client and API response/error types. Define route metadata and capabilities from the existing navigation. Add reusable app shell/header and feedback states. Keep `/` and the iframe functional during this work.
2. **Representative page:** Migrate one straightforward register, recommended Buyers & credit, into a TanStack route using shared `PageHeader`, `KpiCard` (if needed), `FilterBar`, and `DataTable`. Verify its existing CRUD, search, empty/loading/error states, permission behavior, and small-screen layout against the current HTML screen.
3. **Similar registers:** Migrate Products & plants, Samples, and Market opportunities in small groups, using typed page configs only for common listing behavior.
4. **Specialist workflows:** Migrate CRM board/list, invoice editor/detail, 13-stage order detail, ledger screens, shipment map, and Chem Engine as feature-owned routes with shared shell primitives. Preserve their unique calculations and interactions.
5. **Remove iframe:** Only after inventory coverage and parity checks, remove the iframe and legacy renderer/CSS code. Keep `/` as the entry route and decide explicit deep-link paths for the formerly in-memory pages.

### Verification gates for later phases

- Build/typecheck and lint after the API client and each migration group.
- Route test for every migrated page and detail state.
- Behavior checks for navigation, filters, sorting, pagination, forms, dialogs, notification/error/loading states, calculation parity, and database writes.
- Verify role visibility and backend authorization separately; do not infer API security from hidden client UI.
- Responsive checks at desktop, tablet, and narrow mobile widths.
- Confirm that no static demo fallback is mistaken for live API data and that demo records remain labeled.

## Phase 1 conclusion

The reusable React primitives and a working PostgreSQL REST API are available, but the visible app remains a monolithic HTML/JavaScript application with in-memory navigation and duplicated markup. Begin with the typed API client and a low-risk register page, then migrate in small feature groups. Do not migrate the order workflow, finance calculations, or chemical lab until a representative route has passed parity checks.

**Not performed in this audit:** route-by-route browser interaction testing, API authorization testing, responsive screenshot verification, or page migration. The audit is based on source inspection.
