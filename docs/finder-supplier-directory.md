# Supplier directory integration — Buyer and supplier finder

Integration of the Reevol Source supplier directory (supplier discovery by HS
code) into the existing One Radar application, surfaced in the **Find buyers &
suppliers** (Finder) tab alongside the shipment data already analysed there. No
new application was created; the existing FastAPI backend and TanStack/React
frontend were extended in place.

The provider is deliberately **never named in the UI** — the panel labels the
data `Supplier directory` (same "don't surface the vendor" rule applied to the
Price vs China tab). The name appears only in backend code, environment
variable names and this document.

## 1. Where it fits (integration points found)

| Layer          | Existing pattern                                                                              | What was added                                                                                                                             |
| -------------- | --------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| Frontend view  | `src/components/one-radar/crmradar/finder.tsx` — early-returns over imported shipment data     | `SuppliersPanel` rendered on **every** branch of the view, including the "no shipment data" branch, so the tab is useful from the first click |
| Frontend client| `src/lib/one-radar/comtrade.ts`-style typed module calling `api()` (same-origin cookie auth)   | `src/lib/one-radar/reevol.ts` — `fetchSuppliers()`                                                                                          |
| Backend client | `core/comtrade.py` — env config, `_http_get` seam, TTL cache, typed `*Error` with HTTP status  | `core/reevol.py` — same shape: `_http_get` hook (monkeypatched by tests), cache, throttle, `ReevolError`                                     |
| Backend router | `routers/market_radar.py` — `_require_auth` + typed `HTTPException` from upstream errors       | `routers/suppliers.py` — `GET /api/finder/suppliers` (prefix `/api/finder`)                                                                  |
| Config         | `config.py` `os.getenv` with sane defaults, non-fatal when unset                               | `REEVOL_API_KEY`, `REEVOL_BASE_URL`, `REEVOL_TIMEOUT_SECONDS`, `REEVOL_CACHE_TTL_SECONDS`, `REEVOL_MIN_REQUEST_INTERVAL`, `reevol_enabled()` |
| Secrets        | `.env` (gitignored) → `compose.yaml` env passthrough                                           | `REEVOL_API_KEY` in all three, blank placeholder in `.env.example`                                                                          |
| Tests          | `backend/test_comtrade.py` scripted transport double; `src/test/*.test.tsx` fetch mock         | `backend/test_reevol.py` (39), `src/test/finder-suppliers.test.tsx` (10)                                                                    |

## 2. Architecture

```
Browser ──cookie session──▶ FastAPI /api/finder/suppliers ──▶ (no local table — pass-through)
                                       │
                                       │ GET /suppliers/by-hs-code/{hs}  or  /suppliers/search
                                       │ Authorization: Bearer ${REEVOL_API_KEY}
                                       ▼
                          https://source.reevol.com/api/v1
```

Unlike the trade-statistics tab (which stores rows in PostgreSQL), supplier
profiles are a **live directory lookup**: results are cached in-process only,
never written to the database, and never duplicated. Reads are proxied through
the backend so the key never reaches the browser.

### Query routing (one endpoint, three modes)

The backend decides what a search-box entry is, so client and server cannot
disagree:

| Input              | Mode      | Upstream call                          |
| ------------------ | --------- | -------------------------------------- |
| `3901`, `291539`, `29`, `2915.39`, `2915 39` | `hs_code` | `GET /suppliers/by-hs-code/{digits}` |
| `108-65-6` (CAS), `acme`               | `name`    | `GET /suppliers/search?query=…`        |
| `2915390` (7 digits)                   | `invalid` | **none** — returns guidance            |

- A query counts as an HS code only when it is **digits plus dot/space
  separators** — the `-` in a CAS number disqualifies it — *and* normalises to
  exactly 2, 4 or 6 digits, which is all the directory accepts. A wrong-length
  digit string is reported as `invalid` with an explanatory note rather than
  silently truncated, and costs no upstream call.
- `invalid` is **user guidance, not a failure**: HTTP 200 with an empty list,
  so the UI shows a hint, not an error.

### Key and rate-limit policy

- `REEVOL_API_KEY` is read from the backend environment only. It is sent in the
  `Authorization: Bearer` header, **never in a URL** (URLs get logged), never
  returned in a response body, never logged — logs carry the HTTP status only.
  The directory's read endpoints work anonymously; the key only raises the
  limit (300 req/min vs 60 req/min per IP).
- Throttle: `REEVOL_MIN_REQUEST_INTERVAL` default **0.2 s** between upstream
  calls (the documented 300/min ceiling).
- Cache: in-process TTL, `REEVOL_CACHE_TTL_SECONDS` default **1800 s**, keyed on
  path + params. Failures are never cached, so a 429 does not poison the cache;
  `bust_cache=true` (the panel's **Refresh** button) forces a fresh call.
- No automatic key switching, no second key: this provider has a single key
  and its read tools are free, so there is nothing to fall back to.

### Error taxonomy (from `core/reevol.py`, credential-free messages)

| Condition                    | `ReevolError` | HTTP to browser |
| ---------------------------- | ------------- | --------------- |
| HS code wrong length / too short a name | `bad_request` | 400 (before any upstream call) |
| Key rejected (401)           | `auth`         | 401             |
| Key tier not allowed (403)   | `auth`         | 403             |
| Rate limited (429)           | `rate_limit`   | 429             |
| Upstream 5xx                 | `upstream`     | 502             |
| Unparsable body              | `bad_response` | 502             |
| No such supplier (404)       | `not_found`    | 404             |
| Timeout / unreachable        | `timeout`      | 504             |
| Unexpected exception         | —              | 500 `Could not look up suppliers` |

### Response envelope

```json
{
  "mode": "hs_code", "query": "291533", "hs_code": "291533", "heading": "2915",
  "results": [{ "id": "…", "slug": "…", "legalNameEn": "…", "legalNameZh": null,
                "hqCity": "…", "hqCountry": "…", "industryPrimary": "…",
                "hsCodes": ["2915","2916"], "visibilityScore": 0.42, "url": "…" }],
  "related_results": [{ "…same card shape…": "…" }],
  "match": "related",
  "source": "Supplier directory", "source_url": "https://source.reevol.com/",
  "kind": "supplier_directory",
  "note": "Supplier profiles are directory data — a starting point for due diligence, not a verified audit, a supplier recommendation or a live quotation.",
  "key_configured": true
}
```

Only the ten `CARD_FIELDS` are kept, so the frontend contract is stable when
the provider adds fields; unusable entries (no name and no slug) are dropped.

**Exact vs related matching.** The entered code is never overwritten: `query`
keeps the term as typed and `hs_code` the normalised code, with any broader
4-digit heading reported separately in `heading`.

- The full code is looked up exactly as entered first, and only cards that
  **list that code themselves** count as `results` (`match: "exact"`) — a
  non-empty response is never assumed to mean exact matches.
- When a code longer than four digits finds nothing — or the caller passes
  `include_related` — the 4-digit heading is looked up too; its cards come back
  in `related_results` (`match: "related"`), kept out of the exact list so the
  two are never silently mixed. A heading card that also lists the full code is
  promoted to `exact`.
- A heading-lookup failure keeps any exact results (widening is enrichment);
  with no exact results it surfaces as the usual error, because the heading was
  the whole point of the call.
- `match` is `exact` | `related` | `name` | `none` | `invalid` and always
  reflects the lists actually returned.

## 3. Files created / modified

**Created**

| File                                | Purpose                                                        |
| ----------------------------------- | -------------------------------------------------------------- |
| `backend/core/reevol.py`            | Upstream client: transport seam, cache, throttle, normalisation |
| `backend/routers/suppliers.py`      | `GET /api/finder/suppliers` (session auth)                      |
| `src/lib/one-radar/reevol.ts`       | Typed frontend client                                          |
| `backend/test_reevol.py`            | 49 tests: routing, mapping, errors, cache, exact/related, credentials |
| `src/test/finder-suppliers.test.tsx`| 19 tests: panel states, params, match scope, deep links          |
| `docs/finder-supplier-directory.md` | This document                                                  |

**Modified**

| File                                | Change                                                                                     |
| ----------------------------------- | ------------------------------------------------------------------------------------------ |
| `backend/config.py`                 | `REEVOL_*` settings + `reevol_enabled()`                                                    |
| `backend/routers/__init__.py`       | Register `suppliers.router`                                                                 |
| `.env` / `.env.example` / `compose.yaml` | `REEVOL_API_KEY` (real value only in gitignored `.env`)                                |
| `src/components/one-radar/crmradar/finder.tsx` | `SuppliersPanel` + wired into all four render branches                             |
| `src/routes/_app.finder.tsx`        | `validateSearch` accepts numeric `q` (see §7 — pre-existing bug fixed)                      |
| `src/test/fetch-mock.ts`            | `/api/finder/suppliers` mock driven by `q`                                                  |
| `src/one-radar.css`                 | `.sup-tools` control row at the end of the enterprise layer                                 |

No existing table, endpoint or view was repurposed; `tradeRows`, dataset
import and every shipment calculation are untouched.

## 4. Frontend behaviour

`SuppliersPanel` sits directly under the search form on **all** branches of
`FinderView`, including "Load shipment data to search" — the supplier lookup
never depends on an imported CSV.

- **Fetch trigger:** the applied term `q` (form submit), plus `country` (the
  Filter submit), `refresh` counter and the exact/related switch. Nothing fires
  while the box is empty, and state resets when the term changes; a stale
  response is discarded via a `live` flag.
- **States:** loading skeleton (`.sk-bone`, only before first data), error card
  with **Try again**, `invalid` guidance, empty state, results table.
- **Match scope switch** (shown when the entry could be an HS code):
  **Exact HS code** (default) / **Include related HS codes**. The default
  fetches the heading only as a labelled fallback when the entered code has no
  exact match; turning related on also fetches it *beside* exact matches.
- **Tables:** exact results and related results render as **separate tables**,
  each with a **Match** column — `Exact match`, `Related HS heading` or
  `Product/industry match` — so broader records are never labelled exact. Each
  table lists Supplier (name + Chinese name), Country, City, Industry, HS codes
  (first 4), Match and a **Profile** link to the provider's public page.
  Columns are `—` when a field is missing; a supplier with no name falls back
  to its slug.
- **Messaging:** exact → `N suppliers matching exact HS code 291533`; related
  fallback → banner `No exact supplier profiles indexed for HS 291533.
  Showing related suppliers under HS heading 2915.`; nothing at all → `No
  suppliers found for HS code 999999. Try a broader HS code or product
  description.`; a text query keeps the name-search wording.
- **Footer line:** attribution + how it matched (+ country filter) + the
  directory disclaimer, as a `mono` footnote under the table.
- **Controls:** optional country input, **Filter** (applies country + refresh),
  **Refresh** (busts the cache). Header subtitle always states the outcome:
  `2 suppliers matching exact HS code 3901` / `3 suppliers under HS heading
  2915` / `No suppliers matched …` / `Looking up …`.
- A malformed payload degrades to the empty state instead of crashing the tab
  (`Array.isArray` guards on `results`, `related_results` and `hsCodes`).

## 5. Verification you can repeat

```bash
# Backend suites
cd backend && python -m pytest -q                          # offline
# with the scratch test DB (never app data):
docker run --rm --network tidy-file-inspector-maincopy_default \
  -v "$PWD/backend:/w" -w /w -e TEST_DATABASE_URL="postgres://tidy:change-this-password@db:5432/app_test" \
  python:3.12-slim bash -c "pip install -q pytest psycopg_pool 'psycopg[binary]' fastapi httpx pydantic; python -m pytest -q"

bunx tsc --noEmit && bunx vitest run && bunx vite build
```

Backend rebuild required (the api service has no bind mount):

```bash
docker compose -p tidy-file-inspector-maincopy up -d --build api
```

Live spot checks (session cookie, key never in the output):

```bash
curl -s -b cookie.jar 'http://127.0.0.1:3015/api/finder/suppliers?q=3901&limit=3'
curl -s -b cookie.jar 'http://127.0.0.1:3015/api/finder/suppliers?q=108-65-6'   # mode: name
curl -s -b cookie.jar 'http://127.0.0.1:3015/api/finder/suppliers?q=2915390'    # mode: invalid + guidance
curl -s -b cookie.jar 'http://127.0.0.1:3015/api/finder/suppliers?q=3901&country=India'
curl -s 'http://127.0.0.1:3015/api/finder/suppliers?q=3901'                     # 401 without a session
curl -s -o /dev/null -w '%{http_code}\n' 'http://127.0.0.1:3014/finder?q=3901'  # 200 (was 307, see §7)
```

### Test results

| Suite                                            | Result                           |
| ------------------------------------------------ | -------------------------------- |
| Backend offline (`python -m pytest -q`)          | **92 passed, 4 skipped** (39 new)|
| Backend with scratch DB                          | **96 passed**                    |
| Frontend (`bunx vitest run`)                     | **72/72** (10 new)               |
| `bunx tsc --noEmit`                              | exit 0                           |
| `bunx vite build`                                | exit 0                           |
| ESLint on the new/edited files                   | clean (`finder.tsx` remains at its pre-existing baseline) |

## 6. What the tests cover

**Backend (49):** HS routing for 2/4/6-digit codes and dotted/spaced forms;
CAS numbers never become HS queries; wrong length → `invalid` with **no**
upstream call; bad HS / too-short name rejected before any call; country,
`businessType` and limit forwarded; field normalisation (extra upstream fields
dropped, `hsCodes` coerced to strings, non-list → `[]`, nameless cards
dropped); empty, missing-key, non-dict and malformed payloads; 429/401/403/5xx
/timeout/unparsable mappings; failures not cached; Bearer header present while
the key never appears in the URL or in any response; key optional; cache hit,
`bust_cache`, per-query keys and TTL expiry; route registration across both
FastAPI nesting shapes; session required; attribution present; **the
`invalid`-mode note is not clobbered by the generic source note** (a real bug
found while testing); upstream errors mapped without leaking credentials.

**Exact vs related (9 of the 49):** a non-empty response whose cards do not
list the entered code is *not* exact — it widens to the heading and reports
those cards as related; only cards carrying the code count as exact; a
four-digit heading search is exact and never widens; `include_related` fetches
the heading beside exact matches (and deduplicates across the two lookups); an
empty four-digit search reports `none` with no second call; the entered code
survives dot/space normalisation untouched; a failed heading lookup keeps exact
results but is raised when the heading was the only chance; name searches carry
no HS fields; the router forwards `include_related` and reports both lists.

**Frontend (19):** results render with no shipment data; headers in order
(including the Match column); profile links; neutral source label with the
disclaimer and **no vendor name**; `q`/`country`/`bust_cache` reaching the
backend; Refresh busts the cache; invalid, name-empty and HS-empty states show
guidance with no table; upstream failure shows the typed message plus retry and
no credential; no panel before a search; changing the term re-queries; **a
numeric HS code in a deep link reaches the view as a string**; exact results
label and count themselves; the 4-digit fallback arrives in one browser call
and is labelled related (never exact); `291533` → related `2915` with the
fallback banner; `2915` is an exact heading search; a 6-digit code with exact
matches shows only them; the switch defaults to exact and `include_related=true`
opens a second, separately labelled table.

## 7. Pre-existing bug found and fixed: `?q=<HS code>` deep links lost the term

**Symptom.** `GET /finder?q=3901` answered **307 → `/finder`**, silently
dropping the term, while `/finder?q=abc` returned 200. Only numeric values were
affected — and numeric values are exactly what the Finder is queried with (HS
codes), including the app's own "Find buyers & suppliers" links from the
dashboard, CRM, chemistry library and signals.

**Cause.** TanStack Router's default search parser is
`parseSearchWith(JSON.parse)`, so `q=3901` arrives as the **number** `3901`.
`_app.finder.tsx` validated `typeof s.q === "string"`, discarded the number,
and the router re-serialised the now-empty search as a redirect. Every full
page load or refresh of an HS-code deep link therefore lost its query. The file
was byte-identical to the original, so the bug pre-dated this work.

**Fix.** `validateSearch` now accepts a finite number as-is (returning it
unchanged means it serialises back to the exact URL it came from, so there is
**no redirect at all**), and `FinderRoute` coerces with `String(search.q)` when
passing `initialQ` to the view. String queries behave exactly as before.

**Verified:** `/finder?q=3901`, `?q=2915.39`, `?q=003901`, `?q=abc`, `?q=`,
`?foo=1` and bare `/finder` all return 200 with `redirect_url` empty and
`hops=0`; a router-level regression test asserts `search` stays `{q: 3901}` and
the input shows `3901`.

## 8. Assumptions and limitations

- Supplier data is a **directory listing**, not a verified audit, a supplier
  recommendation or a quotation — stated in every response and shown in the UI.
  Profile links point at the provider's public page for the user to judge.
- No database table: profiles are re-read from the directory (6-hourly
  freshness upstream, 30-minute cache here), so there is nothing to sync,
  deduplicate or migrate, and no Admin sync endpoint was needed.
- Coverage is provider-defined: profiles are indexed at 4-digit heading level,
  so a 6-digit code such as `291533` legitimately has no exact matches. It
  falls back to its heading (`2915`) with an explicit "no exact profiles"
  message — the wider records are always labelled *Related HS heading* — and
  only when neither the code nor the heading has profiles does the empty state
  appear (`No suppliers found for HS code …`), rather than treating it as an
  error.
- The country filter takes a free-text canonical country name (`India`,
  `China`, …); there is no country dropdown yet because the Finder has no
  country reference source — a possible follow-up alongside a result-count
  label ("showing 12 of …") if the provider exposes totals.
- `business_type` (`manufacturer` / `trading_company` / `any`) is plumbed
  through the API but not yet exposed in the panel.
- Provider availability, quota and schema are outside our control; any outage
  surfaces as a retryable error card, never as fabricated data.
