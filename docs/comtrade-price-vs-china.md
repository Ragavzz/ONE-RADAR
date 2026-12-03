# UN Comtrade integration — Market Radar → Price vs China

Integration of the official UN Comtrade API (`https://comtradeapi.un.org/`) into
the existing One Radar application, surfaced in the **Market Radar → Price vs
China** tab. No new application was created; the existing FastAPI backend,
PostgreSQL database and TanStack/React frontend were extended in place.

## 1. Existing project analysis (integration points found)

| Layer             | Technology                                                                                                                                              | Pattern used for this integration                                                                                                                                         |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Frontend          | TanStack Start + React 19 + Vite, routes in `src/routes/_app.*.tsx`                                                                                     | New section component inside the existing `/pricecomp` route                                                                                                              |
| Workspace store   | `src/lib/one-radar/ws.tsx` polls `/api/collections/...`, exposes `api()`, `useWS()`, `useFmt()`, `isAdmin()`                                            | New client module reuses `api()` (same-origin cookie auth)                                                                                                                |
| Backend           | FastAPI, one module per concern (`config.py`, `core/`, `models/`, `routers/`), raw SQL via psycopg3 pooled connections                                  | New `core/comtrade.py` (upstream client), `core/comtrade_store.py` (SQL), `routers/market_radar.py` (endpoints) — same shape as the NVIDIA chat proxy (`routers/chat.py`) |
| Database          | PostgreSQL 17 in Docker (`compose.yaml`); generic JSONB document store `app_records` + dedicated tables (`app_sessions`, `app_files`)                   | New dedicated relational tables `comtrade_trades` + `comtrade_sync_state` (they need numeric aggregates, indexes and a natural-key unique constraint — see §5)            |
| Schema migration  | Idempotent `CREATE TABLE IF NOT EXISTS` executed at app startup in `core/db.py::initialize_database()`                                                  | Extended `SCHEMA_SQL`; existing tables and data untouched                                                                                                                 |
| Price vs China UI | `src/routes/_app.pricecomp.tsx` → `PriceCompView` (`src/components/one-radar/crmradar/pricecomp.tsx`), computes from local `tradedata` shipment records | New `comtrade-panel.tsx` mounted inside `PriceCompView`; existing shipment/price logic unchanged                                                                          |

## 2. API integration architecture

```
Browser ──cookie session──▶ FastAPI /api/market-radar/* ──▶ PostgreSQL (comtrade_trades)
                                   │
                                   │ sync only (Admin): GET /data/v1/get/C/{freq}/{HS}
                                   ▼
                          https://comtradeapi.un.org
                          subscription-key = PRIMARY (fallback: SECONDARY)
```

- Reads are served **from Postgres** — the browser never triggers an upstream
  call and the API key never leaves the backend.
- `POST .../sync` (Admin only) fetches from UN Comtrade and upserts.
- Endpoint and parameters follow the official spec (identical to UN Comtrade's
  own `comtradeapicall` package):

  `GET https://comtradeapi.un.org/data/v1/get/{typeCode}/{freqCode}/{clCode}`
  with `reportercode, period, cmdCode, flowCode, partnerCode, maxRecords,
format=JSON, breakdownMode=classic, includeDesc, subscription-key`.

  Response envelope `{"data": [...], "count": n}`; fields are the published
  Comtrade data items (`period`, `cmdCode`, `cmdDesc`, `reporterDesc`,
  `partnerDesc`, `flowDesc`, `primaryValue`, `qty`, `qtyUnitAbbr`, `netWgt`,
  `cifValue`, `fobValue`, …).

- **Key policy** (`COMTRADE_KEY_MODE`, configurable):
  - `primary` — always the primary key.
  - `secondary` — always the secondary key.
  - `fallback` (default) — primary first; the secondary key is tried **only**
    when the primary fails authentication (HTTP 401/403).
  - On HTTP 429 the secondary key is **never** used unless
    `COMTRADE_SECONDARY_ON_RATE_LIMIT=true` (default `false`): both portal keys
    are a pair of one subscription and share its quota, so they must not be used
    to bypass account-level limits.
- Error taxonomy: `not_configured → 503`, invalid query → `400`, auth → `502`,
  rate limit → `503`, timeout/network → `504`, malformed upstream → `502`.
  Messages are credential-free; logs only say "primary"/"secondary" key.
- Caching: (a) reads served from the database, (b) in-process TTL cache of
  upstream responses (`COMTRADE_CACHE_TTL_SECONDS`, default 1 h) so repeated
  syncs of an unchanged slice cost no quota — manual Sync sets `bust_cache`,
- Rate limiting: minimum interval between upstream calls
  (`COMTRADE_MIN_REQUEST_INTERVAL`, default 0.5 s), bounded retries with
  backoff honouring `Retry-After`, hard cap on periods per sync
  (`COMTRADE_MAX_PERIODS_PER_SYNC`, default 12).

## 3. Files created / modified

**Backend (Python)**

| File                              | Change                                                                                                                       |
| --------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `backend/config.py`               | + COMTRADE_* settings (keys, mode, timeout, retries, cache, caps)                                                            |
| `backend/core/comtrade.py`        | **new** — upstream client, validation, error taxonomy, key selection, throttle/cache, record normalisation, unit-value rules, official reporter reference download |
| `backend/core/comtrade_store.py`  | **new** — upsert (natural key), filtered/paginated queries, trend aggregation, sync-state bookkeeping, country reference (official + local) |
| `backend/core/comtrade_mapping.py`| **new** — pure Excel column mapping (12 columns, flow-aware origin/destination, unit price, never-fabricate rules)            |
| `backend/routers/market_radar.py` | **new** — the seven endpoints                                                                                                  |
| `backend/routers/__init__.py`     | registers the new router                                                                                                     |
| `backend/core/db.py`              | `SCHEMA_SQL` += `comtrade_trades`, `comtrade_sync_state`, `comtrade_reference_countries`, 6 indexes                           |
| `backend/test_comtrade.py`        | **new** — 41 tests (upstream, normalisation, dedupe, router contract, role gates, Excel mapping, reference cache, export)     |

**Frontend (TypeScript/React)**

| File                                                   | Change                                                                                     |
| ------------------------------------------------------ | ------------------------------------------------------------------------------------------ |
| `src/lib/one-radar/comtrade.ts`                        | **new** — typed client for the endpoints + formatting helpers + `EXCEL_COLUMNS`/`excelCsvRows` (the hardcoded country list was **removed**) |
| `src/components/one-radar/crmradar/comtrade-panel.tsx` | **new** — reference-driven filters, KPIs, charts, tables, states, sync + CSV export actions, source note |
| `src/components/one-radar/crmradar/pricecomp.tsx`      | mounts `<ComtradePanel>` in the existing Price vs China tab (both normal and empty states) |
| `src/test/fetch-mock.ts`                               | fixtures for the new endpoints (smoke tests)                                               |
| `src/test/comtrade-mapping.test.ts`                    | **new** — Excel column order + empty-cell rules                                            |

**Config / Docker**

| File                              | Change                                                                                                            |
| --------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| `compose.yaml`                    | `api` service env += `COMTRADE_PRIMARY_API_KEY`, `COMTRADE_SECONDARY_API_KEY`, tuning vars (all from host `.env`) |
| `.env`                            | actual keys added here (gitignored; never committed)                                                              |
| `.env.example`                    | documented placeholders + key-policy notes                                                                        |
| `docs/comtrade-price-vs-china.md` | this document                                                                                                     |

## 4. Backend endpoints

All under session-cookie auth (401 without a valid session).

| Method | Path                                         | Purpose                                                                                                                                                                                  |
| ------ | -------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| GET    | `/api/market-radar/price-vs-china`           | rows + totals + summary + `by_origin` (per-partner totals over the whole slice); filters: `hs_code` (exact/prefix), `reporter_code`, `partner_code`, `flow_code`, `freq_code`, `period_from`, `period_to`, `search`, `limit`/`offset` pagination |
| GET    | `/api/market-radar/price-vs-china/trend`     | per-period aggregates (value, qty, net weight, unit value) for one HS code                                                                                                               |
| GET    | `/api/market-radar/price-vs-china/status`    | configured flag, provider, key mode, recent sync state — never the keys                                                                                                                  |
| GET    | `/api/market-radar/price-vs-china/countries` | reporter/partner codes present in local data                                                                                                                                             |
| GET    | `/api/market-radar/price-vs-china/reference` | **official** reporter list (UN Comtrade `Reporters.json`, cached) + partners (same code space + `World`=0) + flows + frequencies + classifications                                       |
| GET    | `/api/market-radar/price-vs-china/export`    | the filtered slice mapped onto the 12 Excel columns (`columns`, `rows`, `total`, `truncated`, `country_rules`, `unit_price_note`); same filters as the list endpoint, `limit` ≤ 5000 (default 1000) |
| POST   | `/api/market-radar/price-vs-china/sync`      | fetch + upsert a slice — **Admin role only** (403 otherwise, checked as a route dependency so it fires _before_ body validation)                                                         |

Sync body: `hs_code`, `reporter_code` (default 699 India), `partner_code`
(default 156 China), `flow_code` (M/X/R/I), `freq_code` (A/M), `classification`
(HS/HS6/SITC/BEC), `period_from`, `period_to`, `bust_cache`.

## 5. Database changes

Three new tables only (created idempotently at startup; **no existing table,
data or credential was modified**):

```sql
comtrade_trades
  natural-key UNIQUE (classification_code, cmd_code, reporter_code,
                      partner_code, flow_code, period)   -- re-sync ⇒ upsert, never duplicates
  indexes: cmd_code, reporter_code, partner_code, period, flow_code,
           (reporter_code, partner_code, period)
  values:  trade_value_usd, qty + qty_unit_code/qty_unit (as reported),
           net_wgt_kg, cif/fob, currency='USD',
           unit_value_usd_per_t + unit_value_basis (why it may be NULL)

comtrade_sync_state (slice_key PK, last_period, last_synced_at/by, last_error)

comtrade_reference_countries (code PK, name, iso2, iso3, is_group, fetched_at)
  -- official UN Comtrade reporter list, refreshed at most every 7 days
  -- (upserted on `code`, so a refresh never duplicates rows)
```

**Unit-value rule** (`compute_unit_value`):
`unit_value = trade_value_usd / net_wgt_kg * 1000` (US$/t) computed **only**
when the trade value exists and the net weight is reported and positive;
otherwise NULL with `unit_value_basis` explaining why (`missing_net_weight`,
`invalid_net_weight`, `missing_trade_value`). The UI shows "—" plus the reason.

**Per-origin aggregate** (`query_trades` → `by_origin`): a SQL
`GROUP BY partner_code, partner_name` over the *whole* filtered slice (not the
current page), ordered by volume descending, returning `partner_code/name`,
`records`, `periods`, `trade_value_usd`, `net_wgt_kg`, `unit_value_rows`,
`unit_value_usd_per_t` (same value ÷ weight rule), `min_unit_value`,
`max_unit_value`. It feeds the legacy “Origins compared” table and the
price-by-origin chart, so the numbers stay right even when a slice holds more
rows than the requested page size.

## 6. Frontend — how the tab works

`/pricecomp` (Market Radar → Price vs China) keeps its existing shipment-based
price comparison **and** renders the Comtrade data in the *same legacy layout*
(`ComtradePanel`), so the section reads like the rest of the tab instead of
looking like a bolted-on widget. Shared price formatters (`pT`, `pRange`, `OC`)
moved to `crmradar/shared.tsx` so both the shipment sections and the Comtrade
section render ₹/kg ($/t) identically.

- **Toolbar** (`price-toolbar` / `price-search` / `price-quick`, the same
  markup the search bar above uses): HS code input (prefilled from the product
  being compared, never overwritten once the user types), **Apply filters**,
  **Sync from UN Comtrade** (Admin; others see “Sync needs the Admin role”),
  plus Reporter / **Origin** / Direction / Period / From–To selects. The
  **Origin** select is the *focus* origin: it drives the focus series in the
  by-period chart and the target of Sync. Reads always compare **every origin
  stored** for that HS/reporter/direction/period, so syncing China, then
  Germany, then the USA builds up a real comparison.
- **KPI strip** (`price-kpis`, same four labels as the shipment section):
  China-origin price (with share of volume), Other origins (names listed),
  Our price (from `priceComp`, with the % vs the China unit value), Cheapest
  origin.
- **Chart row** (`price-charts`): “Price by country of origin” (horizontal bar
  of unit value per partner, dashed ref line = our price) and “China vs other
  origins, by period” (columns of the focus origin vs all origins, plus our
  price as a flat series).
- **“Origins compared” table** (legacy columns): Origin, Volume, Avg price,
  Price range, vs China, vs our price — plus **Periods** and **Records**
  instead of the shipment table’s “Exporters”/“Markets”, because Comtrade is
  country-level customs data and has no company names.
- **“Trade records” table** (record detail, with pagination): period, product
  + HS code, reporter, partner, direction, trade value (₹/$ pair), quantity +
  unit, net weight, unit value (reason shown when absent), source.
- **States**: loading, empty (role-aware hint), error with Retry.
- **Source note** (`.msg note`, same footer style as the rest of the tab):
  provider + link, _last synced at … by …_, and the statement that these are
  international customs trade statistics and the unit value is a calculated
  average — **not** supplier quotations or China domestic chemical prices.
- Reads hit `/api/market-radar/price-vs-china` (all origins) plus two
  `/trend` calls (focus origin and all origins); the API key never reaches the
  browser, and syncing is Admin-gated on the backend.

## 7. Docker configuration

Environment passed to the `api` container (from the gitignored root `.env`):

```env
COMTRADE_PRIMARY_API_KEY=…        # actual key lives only in .env
COMTRADE_SECONDARY_API_KEY=…
COMTRADE_KEY_MODE=fallback
COMTRADE_SECONDARY_ON_RATE_LIMIT=false
COMTRADE_TIMEOUT_SECONDS=30
COMTRADE_MAX_RECORDS=2500
COMTRADE_MAX_RETRIES=2
COMTRADE_MIN_REQUEST_INTERVAL=0.5
COMTRADE_CACHE_TTL_SECONDS=3600
COMTRADE_MAX_PERIODS_PER_SYNC=12
```

Rebuild and test:

```bash
docker compose build api
docker compose up -d db api
curl -s http://127.0.0.1:3015/health          # {"ok":true}
docker compose logs -f api                    # startup + sync logs (no keys)
docker compose exec db psql -U tidy -d tidy_files \
  -c "SELECT period, cmd_code, trade_value_usd, unit_value_usd_per_t FROM comtrade_trades;"

# backend suite (offline)
docker compose exec api python -m pytest test_comtrade.py test_api_contract.py -q
# backend suite incl. the real-SQL by_origin test (scratch DB, never app data)
docker compose exec db createdb -U tidy app_test   # once
docker run --rm --network <project>_default -v "$PWD/backend:/app" -w /app \
  --entrypoint sh python:3.12-slim -c \
  "pip install -q -r requirements.txt pytest httpx; \
   TEST_DATABASE_URL=postgres://tidy:$POSTGRES_PASSWORD@db/app_test \
   python -m pytest test_comtrade.py test_api_contract.py -q"
```

The scratch database is created separately (`app_test`) and the test only
deletes the `cmd_code='291533'` rows it inserted itself, so existing data is
untouched.

## 8. Test results

**Automated**

- Backend `pytest` (offline, no DB/network): **39 passed, 2 skipped** —
  endpoint/parameter contract, normalisation, unit-value rules, missing data,
  invalid HS/flow/period, invalid key → fallback → credential-free failure,
  429 → no key switching (and allowed switching when policy enables it),
  timeout, cache behaviour, upsert dedupe, sync-state error recording,
  session/role gates (including 403-before-422 for non-Admin sync), response
  credential leakage, the Excel column mapping and the export/reference route
  contracts. The two real-SQL tests are skipped offline.
- Backend `pytest` **with a scratch database** (`TEST_DATABASE_URL`, see the
  command in §7): **41 passed** — adds
  `test_query_trades_groups_by_origin_over_the_whole_slice`, which runs the
  real `GROUP BY` against Postgres (China 5 periods vs Germany, unit value =
  value ÷ weight, min/max, volume-desc order, page size ignored by the
  aggregate, partner filter respected), and
  `test_official_reference_countries_is_cached_and_survives_a_bad_upstream`
  (empty cache + dead upstream → no reference; one refresh caches it; a fresh
  cache is served without any upstream call; a later upstream failure still
  serves the cached list; re-syncing updates rows instead of duplicating).
  They only touch `cmd_code='291533'` rows and the reference codes they write
  inside the `app_test` database, never application data.
- Frontend `bun run test` (vitest, includes /pricecomp smoke render, the
  Comtrade filter-submit regression test, the legacy-layout test, the
  official-reference selector test, the Excel-column preview test and
  `src/test/comtrade-mapping.test.ts`): **59 passed**.
- `tsc --noEmit`: clean. `eslint` on all new/modified files: clean (the
  repo-wide legacy errors are in untouched files).

**Live (Docker, real UN Comtrade API)**

| Scenario                                                         | Result                                                                                                                                                                                      |
| ---------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Successful sync (India ← China, HS 291533, annual 2020-2023)     | ✅ 4 rows, real values/units                                                                                                                                                                |
| Monthly sync (202310-202312)                                     | ✅ 3 rows, freq `M`                                                                                                                                                                         |
| Export flow (India → China, HS 293090)                           | ✅ 1 row; HS 291533 exports → honest 0-row result                                                                                                                                           |
| Duplicate prevention (re-sync same slice)                        | ✅ row count unchanged (natural-key upsert)                                                                                                                                                 |
| Filters + pagination + trend + freq separation                   | ✅ annual/monthly never mix                                                                                                                                                                 |
| Invalid API key (separate container, bogus keys)                 | ✅ HTTP 502, key-free message, 0 key occurrences in logs                                                                                                                                    |
| API timeout (`COMTRADE_TIMEOUT_SECONDS=0.01`)                    | ✅ HTTP 504                                                                                                                                                                                 |
| Rate limit (mock upstream returning 429)                         | ✅ HTTP 503, primary key retried, secondary **not** used, `last_error` recorded without credentials                                                                                         |
| Missing data (HS 999999, no net weight)                          | ✅ stored, `unit_value_usd_per_t` NULL with basis                                                                                                                                           |
| Role gates (Sales session)                                       | ✅ sync 403 “Admin role required” **with a valid body and with an empty body**, read 200                                                                                                    |
| No session                                                       | ✅ 401 on read and on sync                                                                                                                                                                  |
| Invalid/malformed parameters                                     | ✅ 400 (validated before any upstream call) / 422 (schema: `freq_code`, `limit>500`)                                                                                                        |
| Vite proxy (`/api` → backend)                                    | ✅ status/list/trend/sync through the app port (3014 after the port move)                                                                                                                   |
| Re-sync across two runs (2019, then 2019-2023 with `bust_cache`) | ✅ still 5 distinct rows — natural-key upsert, no duplicates                                                                                                                                |
| Upstream error taxonomy (real + mocked transport)                | ✅ invalid key → 502 (tries primary then secondary), mocked 401/401 → 502, mocked 429 → 503, mocked 500 → 502, `TimeoutError` → 504, non-JSON body → 502 — **no key string in any message** |
| `by_origin` aggregate (live, HS 291533 India ← China annual)      | ✅ 5 records / 5 periods, uv 1271.34 US$/t (= 49,723,787 ÷ 39,111,281 × 1000), min 813.0, max 1601.3; `limit=1` still reports all 5 records in `by_origin`                                    |
| Multi-origin comparison (synced Germany 276 alongside China)      | ✅ `by_origin` sorted China → Germany by volume, Germany uv 11305.13 vs China +789.2%                                                                                                        |
| Official country reference (`/reference`)                          | ✅ 255 reporters with M49 + ISO codes (incl. India 699 / China 156 / USA 842), 256 partners (…+ World 0), 4 flows, 4 classifications; **no API key involved**; second call served from `comtrade_reference_countries` with zero upstream traffic |
| Excel export mapping (`/export`)                                   | ✅ 12 columns in worksheet order for the HS 291533 India←China 2020-2024 slice (9 rows), origin = partner / purchasing = reporter, `SUPPLIER`/`PURCHASER`/`SITC` = `null`, every `UNIT PRICE` recomputes exactly (1017.56 = 7,053,658.147 ÷ 6,931,955 × 1000) |
| Export + reference through the Vite proxy (browser path)           | ✅ `/reference` (255/256) and `/export` (12 columns, 9 rows) on `127.0.0.1:3014` after a proxied login                                                                                    |

## 9. Assumptions and limitations

1. **Key hard-fail deviation**: the example `RuntimeError` on a missing primary
   key would crash-boot the whole API (health checks, unrelated modules). The
   project’s existing pattern (`routers/chat.py`: not configured ⇒ 503) was
   used instead: all endpoints work; sync returns
   `503 "UN Comtrade is not configured (set COMTRADE_PRIMARY_API_KEY…)"`.
2. **Secondary-key semantics**: per the portal, primary/secondary are a pair of
   one subscription; they are treated as fail-over credentials, **not** extra
   quota. Rate-limit switching is opt-in and defaults off.
3. Country codes in the filter dropdowns are UN M49/Comtrade codes (699 India,
   156 China, 0 World, …); the backend accepts any 1-3 digit Comtrade code.
4. Trade values are USD (Comtrade reports USD; `currency` column stores it).
   Quantity units are stored exactly as reported (`qtyUnitAbbr`, e.g. kg) and
   the unit value uses net weight — mixing units across rows is avoided by the
   aggregate rule (total value ÷ total net weight), and comparability limits
   are documented in the UI note.
5. Sync is synchronous (upstream timeout 30 s, ≤12 periods, ≤2500 records per
   call); for bulk history use several slices or the async Comtrade jobs (not
   implemented).
6. No background scheduler was added (would be a new service concern); sync is
   on-demand from the UI or via `curl` with an Admin session. `last_synced_at`
   drives the freshness display.
7. Visual browser check wasn’t possible in this session (no desktop browser
   attached); rendering is covered by the vitest smoke test that mounts the
   real `/pricecomp` route, plus SSR/HTML and proxied-API checks.

## 10. Runtime bug found in the browser and fixed

The browser console reported
`TypeError: Cannot read properties of null (reading 'elements')` in
`ComtradePanel` when submitting the filter form. Cause: the submit handler read
`e.currentTarget` **inside** a functional `setFilters` updater. React 19 queues
such updaters and runs them later (inside `basicStateReducer`), by which time
React has already nulled `event.currentTarget`.

Fix (all in `comtrade-panel.tsx`):

- the form element and HS value are read **synchronously in the handler** and
  captured in locals before any state is set;
- the prefill effect that copies the compared product’s HS code into the field
  now records a “touched” flag on typing/submit, so a prefill arriving after
  the user has typed can no longer overwrite (or remount and clear) their
  input — previously it silently reverted a typed code back to the product’s.

Regression coverage: `src/test/app-interactions.test.tsx` submits the real
filter form (re-querying the field, which remounts when the prefill lands) and
asserts the request carries the typed `hs_code`, the value survives, and no
error boundary appears. Verified to **fail** with the old handler (reproducing
the exact browser `TypeError`) and pass with the fix. The vitest setup also
stubs `ResizeObserver`, which jsdom lacks and the chart components need as soon
as real data renders.

## 11. Change on request: the tab's original UI, fed by Comtrade

The panel was first shipped as a self-contained section (own heading, own KPI
cards, its own table styling). The user asked for **the old Price vs China
look, with the Comtrade API behind it**, so the panel was re-rendered inside
the tab's legacy chrome instead of being restyled page-wide:

- the same `price-toolbar` / `price-search` / `price-quick` markup the product
  search bar uses, including the `pcform` submit button;
- the same `kpis price-kpis` strip with the same four labels the shipment
  section uses (China-origin price, Other origins, Our price, Cheapest
  origin);
- the same `chrow price-charts` pair (price by country of origin + a second
  grouped chart), the same `<Chart>` component and the same colour rule
  (`OC`: China `--s2`, India `--s3`, others `--s1`) — the `pT` / `pRange` /
  `OC` helpers were moved to `crmradar/shared.tsx` so both sections format
  prices byte-for-byte identically;
- the same `panel > panel-h + scroll > table` structure for “Origins
  compared”, mirroring the shipment table's columns (Origin, Volume, Avg
  price, Price range, vs China, vs our price) and its volume-descending row
  order;
- the same `.msg note` footer style for source / last-synced / accuracy text.

Two deliberate deviations from the shipment table, for honesty:

1. “Origins compared” ends with **Periods** and **Records** rather than the
   shipment table's “Exporters” and “Markets” — Comtrade is country-level
   customs data and has no company names or buyer markets.
2. Reads deliberately **do not** filter by the Origin select: that select is
   the focus origin (focus series + Sync target), while the table/charts/KPIs
   compare every origin stored for the slice. That is what makes the legacy
   “Origins compared” view meaningful — sync a few origins once, then compare.

Nothing about the shipment-based sections above it was changed, and the
section heading remains “International trade statistics — UN Comtrade” so the
data is never presented as a live market price.

## 12. Chart legend rendered as escaped HTML (fixed)

Screenshot reported in the “China vs other origins, by period” chart:

```
<div class="chleg"><span><i class="sw" style="background:var(--s2)"></i>China</span>…
```

printed as **literal text** above the columns.

Cause — `src/lib/one-radar/charts.tsx`: `chLegend()` returned an HTML
*string*, and `Chart` embedded it as a React child
(`{leg.length ? chLegend(leg) : ""}`). React escapes text children, so the
markup appeared verbatim instead of as elements.

Scope: **every chart in the app** with a legend (more than one series, or
named `refs`) was affected — including the original shipment-based “Price by
country of origin / China vs other origins, by importing market” charts. They
simply weren’t on screen while the tab had no shipment data, so the Comtrade
section was the first legend the browser showed.

Fix: `chLegend()` now returns JSX (`<div className="chleg">…`) built from the
same `kind || "sw"` classes and `border-color` (ref) / `background` (series)
inline styles as before, so the generated markup and CSS are unchanged; only
the rendering path differs. `chLegend` had exactly one call site.

Regression test: `app-interactions.test.tsx` asserts no `.chleg` markup is
ever printed as text anywhere in `/pricecomp`, that every legend contains real
`<i class="sw">` / `<i class="ref">` nodes, and that the Comtrade legend holds
China + All origins as `<span>` items.

## 13. Country selection, Excel column mapping and CSV export

### 13.1 Country selection (no hardcoded country list)

The dropdowns are filled from **official UN Comtrade reference data**, not
from a list in the code:

| Selector | Source |
| --- | --- |
| **Reporter** | `Reporters.json` — the official UN Comtrade reporter file (`https://comtradeapi.un.org/files/v1/app/reference/Reporters.json`): M49 code, name, ISO alpha-2/alpha-3, `isGroup`. 255 entries. |
| **Origin (partner)** | Same file (Comtrade partners use the same M49 code space) **+ `World` (code 0)**, the API's documented "all partners" aggregate. 256 entries. |
| **Direction** | The API's flow codes: `M` Imports, `X` Exports, `R` Re-exports, `I` Re-imports (all four are offered; the earlier UI showed only Imports/Exports). |
| **Period** | Annual (YYYY) or monthly (YYYYMM) with from/to year or "last N months" — both drive `period_from`/`period_to`. |
| **HS code** | Free text, validated by the backend as 2–6 digits, `TOTAL`, or a `lower_upper` range. |

The file is fetched **without any API key** (it is public), throttled like
every other upstream call, and cached in `comtrade_reference_countries`,
refreshed at most every 7 days and upserted on `code` (a refresh never
duplicates rows). `GET /api/market-radar/price-vs-china/reference` serves the
cached list and states where it came from (`source`, `fetched_at`).

Fallbacks, in order, so a selector is never silently empty:

1. fresh cached official rows (no upstream call),
2. download the file and cache it,
3. stale cached rows if the file is unreachable (source says *cached, refresh failed*),
4. the pre-existing `/countries` endpoint (codes present in local trade rows),
5. a visible note in the toolbar: "Country reference unavailable…".

The hardcoded `COUNTRY_OPTIONS` list was **deleted** from
`src/lib/one-radar/comtrade.ts` (it was also wrong: Brazil was coded `76`
instead of `076`). The country selects are disabled while the list loads, so
a half-filled dropdown can never be submitted.

Selecting a country sets `reporter_code` (the reporting country) and
`partner_code` (the focus origin, also the Sync target). Reads are never
narrowed to one partner — the comparison view always shows every origin stored
for the slice.

### 13.2 Excel column mapping

`backend/core/comtrade_mapping.py` is a pure module (no I/O) that maps one
normalised Comtrade record onto the worksheet columns, in this order:

| Excel column | Mapping logic |
| --- | --- |
| `DATA SOURCE` | constant `UN Comtrade` |
| `DATE` | the reporting period, exactly as reported (`YYYY` annual / `YYYYMM` monthly) |
| `HS CODE` | the selected/returned commodity code (`cmdCode`) |
| `SITC` | the returned code **only when the request used the SITC classification** (then `cmdCode` *is* a SITC code); empty otherwise — this project has no HS→SITC crosswalk and never guesses one |
| `PRODUCT DESCRIPTION` | `cmdDesc`; empty when Comtrade reports none |
| `SUPPLIER` | **always empty** — see 13.3 |
| `PURCHASER` | **always empty** — see 13.3 |
| `COUNTRY OF ORIGIN` | flow-aware, see 13.3 |
| `PURCHASING COUNTRY` | flow-aware, see 13.3 |
| `TOTAL VALUE` | `primaryValue` → `trade_value_usd` (USD, as reported) |
| `UNIT PRICE` | `trade_value_usd ÷ net_wgt_kg × 1000` (US$/t, 2 decimals) — `null` unless both are present and > 0 |
| `WEIGHT (KG)` | `netWgt` → `net_wgt_kg`, as reported |

Missing/placeholder values (`null`, empty, `N/A`, `-`) become **empty cells**,
never `0` and never an invented label. The original trade value and net weight
are always preserved next to the derived unit price.

The same mapping feeds the on-screen "Excel export — mapped columns" table and
the CSV download, so what you see is exactly what the file contains. Each API
response also returns `country_rules` and `unit_price_note` explaining how the
cells were produced.

### 13.3 Business definitions of "Country of Origin" and "Purchasing Country"

A Comtrade record states: *reporter R reported flow F with partner P*. The two
worksheet columns are derived from the **direction of trade**, because the same
pair means opposite things for imports and exports:

| Flow | Goods move | `COUNTRY OF ORIGIN` | `PURCHASING COUNTRY` |
| --- | --- | --- | --- |
| `M` Imports | P → R | **partner** (P) | **reporter** (R) — it is the buyer of record |
| `I` Re-imports | P → R | **partner** (P) | **reporter** (R) |
| `X` Exports | R → P | **reporter** (R) | **partner** (P) — the destination market |
| `R` Re-exports | R → P | **reporter** (R) | **partner** (P) |

Example, live: *India reported Imports from China, HS 291533, 2023* →
`COUNTRY OF ORIGIN = China`, `PURCHASING COUNTRY = India`. The same row asked
for as an export of China to India reads `COUNTRY OF ORIGIN = India`,
`PURCHASING COUNTRY = China` — which is why the flow must be chosen, and why
an unknown flow code falls back to the import reading rather than flipping the
pair silently.

A `World` partner (code 0) is kept as reported: `COUNTRY OF ORIGIN = World`.

### 13.4 Why SUPPLIER and PURCHASER stay empty

UN Comtrade is a **country-level customs statistics source**. It reports that
"India imported X US$ of HS 291533 from China in 2023" — it never names the
exporting company, the importer, or any agent. No such field exists in the
response, so the two columns are written as empty cells with a tooltip saying
so. They would only be filled from a separate, verified company data source,
which this project does not have. Fabricating a plausible-looking company name
would make the export look complete while being wrong, so it is deliberately
not done.

### 13.5 Unit price (average trade unit value)

```
UNIT PRICE (US$/t) = trade_value_usd ÷ net_wgt_kg × 1000   (rounded to 2 dp)
```

Computed **only** when the trade value and the net weight are both present and
strictly positive; otherwise the cell is empty (`null` in the API). It is the
same rule and the same rounding as the stored `unit_value_usd_per_t`, so the
export always reproduces the stored figure exactly. The value is an *average
customs trade unit value for a whole year of trade*, not a live market price,
not a supplier quotation and not a China domestic price — the UI and the API
both say so (`unit_price_note`).

### 13.6 Export to CSV

`GET /api/market-radar/price-vs-china/export` (session auth, like every read)
accepts the same filters as the list endpoint and returns:

```jsonc
{
  "columns": ["DATA SOURCE", "DATE", …, "WEIGHT (KG)"],   // worksheet order
  "rows": [ { "DATA SOURCE": "UN Comtrade", …, "flow_code": "M" } ],
  "total": 9,            // matching records
  "truncated": false,    // true when total > rows returned
  "country_rules": { "imports": "…", "exports": "…", "companies": "…" },
  "unit_price_note": "…", "source": "UN Comtrade", …
}
```

`limit` defaults to 1000 and is capped at 5000 (422 beyond that); `total` tells
you when a slice is larger. The download reuses the rows already fetched for
the preview, so the file always matches the screen; the filename encodes the
slice (`uncomtrade-hs291533-M-699-2020-2024.csv`).

The browser side uses the app's existing `ws.downloadCsv()` helper (the same
one the finance/trade views use — no new export machinery), building the 2-D
array from `columns` via the pure helper
`excelCsvRows(rows, columns)`, which is unit-tested on its own.

### 13.7 Verification you can repeat

1. `GET /api/market-radar/price-vs-china/reference` → 255 reporters / 256 partners; call it twice and check `source` says *cached* the second time (no upstream traffic).
2. `GET /api/market-radar/price-vs-china/export?hs_code=291533&reporter_code=699&flow_code=M&freq_code=A&period_from=2020&period_to=2024` → 12 columns, 9 rows; recompute any `UNIT PRICE` as `TOTAL VALUE ÷ WEIGHT (KG) × 1000`.
3. Re-run the same request with `flow_code=X` and a partner that exports to India — `COUNTRY OF ORIGIN` and `PURCHASING COUNTRY` swap sides.
4. On `/pricecomp` (log in as `admin@oneradar.test` / `testpass123`): the Reporter/Origin dropdowns list the official countries (World is only offered as an origin), the Direction dropdown offers all four flows, the "Excel export — mapped columns" table shows the 12 headers with Supplier/Purchaser as "—", and "Export CSV" downloads exactly those rows.

## 14. Global country price list ("all countries" for one product)

### 14.1 The request

> *if i enter hsn code or product name that global level la iruka country
> price list ellamae varanum* — when a product is selected, show that
> product's price for **every country**, not just the two origins synced so far.

### 14.2 How it works (one API call, not one per country)

UN Comtrade's `reporterCode` accepts a **comma-separated list**, so the whole
world fits in a handful of requests — measured live: 252 reporter codes in a
single call returned 477 records for `HS 291533 · Imports · World · 2022–2026`.

- `POST /api/market-radar/price-vs-china/sync` gained two optional body
  fields (Admin only, existing single-country behaviour unchanged):
  - `all_reporters: true` → pull the slice for **every non-group country in
    the official reference** (regional aggregates like ASEAN are skipped);
  - `reporter_codes: ["699", "156", …]` → pull an explicit list
    (validated: 1-3 digits each, deduped, ≤ 400 per request).
- The store (`fetch_and_store_global`) chunks the reporter list so
  `reporters × periods ≤ COMTRADE_MAX_RECORDS` (2500 by default) — with the
  default period window that is **one upstream request** for all countries.
  Each returned record is upserted on the natural key (re-running refreshes,
  never duplicates) and every country that actually reported data gets its
  own `comtrade_sync_state` row with its own record count, so freshness and
  volume stay per country.
- The tab's **"Sync all countries"** button (Admin) sends
  `all_reporters: true` with the current HS code, direction, partner/focus
  origin and period window, then toasts
  `Global sync done: N records from X of 252 countries in K API calls`.

Because the partner/focus origin is carried through, one click gives either:

| Partner selector | Meaning of the resulting list |
| --- | --- |
| **World** (code 0) | each country's average import price for the product, worldwide |
| **China** (156) | each country's average price **imported from China** |

### 14.3 The "Country price list" table

`GET /price-vs-china/list` now also returns `by_reporter` — a server-side
`GROUP BY reporter` over the whole slice (not just the current page), one row
per reporting country with records, periods, value, net weight and the group
unit value (`group value ÷ group net weight × 1000`, same rule as records).
The tab renders it as **Country price list**, sorted **cheapest first**
(countries without a computable weight sink to the bottom as "—"), with a
`vs world avg` column against the slice aggregate.

Live result for `HS 291533 · Imports · World · 2022–2026`: **143 countries**
stored, **138** with a computable price — cheapest Cambodia 571.33 US$/t,
Aruba 38,547.50 US$/t. For `partner = China`: **109 countries**, cheapest
Angola 232.01 US$/t.

### 14.4 Export and tests

The existing CSV export covers the whole synced world automatically (its
filters are the same slice, `limit` up to 5000): after the global sync the
download carries 493 rows whose `PURCHASING COUNTRY` column names all 143
reporting countries — no export code change was needed.

Tests: `validate_reporter_codes` (dedupe/caps/bad codes), comma-separated
`validate_query`, one-call batching + per-country sync state + re-run dedupe,
chunking when the slice exceeds `maxRecords`, the route's `all_reporters`
path (reference used, groups skipped, Admin 403, invalid list → 400), and a
real-Postgres test that `by_reporter` groups, preserves value when weight is
missing and covers the whole slice on a small page. Frontend: the table
renders cheapest-first and "Sync all countries" POSTs `all_reporters: true`
and toasts the country counts.

## 15. Realtime, not mock

### 15.1 What the data is

Every number in the tab comes from the **official UN Comtrade API** with the
keys in the backend `.env` — there is no seeded or mocked row anywhere in the
running app (the fetch-mock fixtures exist only for unit tests, and no seed
script touches `comtrade_trades`). Proven live:

- `POST …/sync` with `bust_cache` for a period the source has not published
  yet (2026) returns `{"fetched": 0, "upstream_count": 0}` — the app reports
  honestly instead of inventing rows;
- `comtrade_sync_state.last_synced_at` stamps every pull
  (`2026-11-01T07:52:17Z`), and `last_synced_by` names the Admin who ran it.

One honest caveat: UN Comtrade is **official customs statistics, not a tick
feed** — monthly figures appear with a publication lag of weeks, annual ones
with months. "Realtime" here means *the newest data UN Comtrade has
published, pulled live automatically*, not sub-second prices.

### 15.2 Automatic live refresh (new)

The tab now keeps its slice fresh **without pressing Sync**:

- **Live chip** in the toolbar: `● Live · synced 3 min ago` (green dot),
  `Live · refreshing from UN Comtrade…` while a pull runs,
  `○ Paused · synced …` when stopped, `⚠ <error>` when a pull fails.
  **Pause live / Resume live** toggles it (Admin only — sync requires the
  role; other users just see the age in the source note).
- **When it pulls**: on load and on every 60-second check, if the visible
  slice (HS · reporter · origin · direction · period) has no rows, has never
  been synced, or its newest `comtrade_sync_state` stamp is **older than
  30 minutes** (`STALE_MS`).
- **Scope of the pull**: mirrors what you are looking at — "All reporting
  countries" or an already-global country list → one batched `all_reporters`
  call; a single selected reporter → that reporter only.
- **Quota guards** (the API subscription is metered):
  1. at most **one automatic pull per slice per 30 minutes** — an empty
     slice (nothing published upstream) or a failing API cannot re-pull on
     every check;
  2. automatic pulls use `bust_cache=false`, so the backend's 1-hour
     in-process cache absorbs repeats — a tab left open costs **at most one
     real upstream call per hour per slice**; the manual Sync buttons still
     use `bust_cache=true` for an immediate fresh pull;
  3. one pull in flight at a time (`inflightRef`), Admin only.
- The **60-second tick** also keeps the "synced X ago" text truthful.

### 15.3 "All reporting countries" (the reporter selector)

The Reporter dropdown now offers **`All reporting countries`** as its first
option, on top of the official reference list. Choosing it sends *no*
`reporter_code`, which the API already understands as "no filter":

| View | Selected country | All reporting countries |
| --- | --- | --- |
| Records table / KPIs / trend | that country only | whole world for the slice |
| CSV export | that country's rows | every country's rows |
| **Country price list** | **global either way** | global either way |
| Sync button | one country (1 call) | batched world (1 call) |

The last row is the §14.2 fix made explicit: `by_reporter` is now computed
with a reporter-less WHERE clause, so the global comparison never collapses
to the selected reporter while the records/KPIs/origins still follow it
(asserted by `test_country_price_list_spans_all_reporters_when_records_are_filtered`
against real Postgres: rows/summary/`by_origin` = India only,
`by_reporter` = every stored country).

Live after the change: `?hs_code=291533&reporter_code=699` → 16 India rows
but **143 countries** in the price list; without `reporter_code` → 844 rows
across all reporters and a CSV export naming **143 purchasing countries**.

### 15.4 Verification you can repeat

1. Open `/pricecomp` as Admin with data older than 30 minutes → the chip
   shows `Live · synced … ago`, then `refreshing…` by itself; the network
   panel shows one POST to `/price-vs-china/sync` (no `bust_cache`).
2. Press **Pause live** → `Paused · synced …`; no further sync POSTs occur.
3. Choose **All reporting countries** → the list request no longer contains
   `reporter_code`, records/KPIs cover every country, and "Export CSV"
   downloads all of them (`uncomtrade-hs291533-M-all-2022-2026.csv`).
4. Re-run the §14.4 checks — they still pass; `by_reporter` stays global
   even with a single reporter selected.
