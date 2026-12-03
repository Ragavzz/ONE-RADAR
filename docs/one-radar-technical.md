# One Radar technical architecture and integration

This document records the current implementation in this repository. It describes the code as it exists today; it does not imply that all business workflows or production controls have been completed or live-tested.

## System overview

```mermaid
flowchart LR
  Browser[Browser<br/>React 19 views]
  Host[TanStack Start host<br/>dev 3000 → host 3014]
  WS[WorkspaceProvider<br/>src/lib/one-radar/ws.tsx<br/>polls every 2 seconds]
  API[FastAPI<br/>port 3001]
  DB[(PostgreSQL 17<br/>JSONB records)]
  Browser --> Host
  Host --> WS
  WS -->|same-origin /api (JSON)| API
  API --> DB
```

> **Status (updated after the React port):** the UI is no longer an iframe around
> `public/one-radar.html`. Every screen is a real TanStack file route rendered by React
> components, with business logic ported into `src/lib/one-radar/`. The legacy
> single-file HTML remains in the repository only as the API's demo-data seed source and
> as the line-by-line porting reference quoted in the code comments.

## Repository components

| Path                         | Responsibility                                                                                                                           |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `src/routes/__root.tsx`      | Root route: React Query + `WorkspaceProvider`, CSS loading, 404 and error boundaries.                                                   |
| `src/routes/_app.tsx`        | Layout route rendering the app shell (auth gate, rail, topbar) for all One Radar screens.                                               |
| `src/routes/_app.*.tsx`      | 51 screen routes — one URL per One Radar screen (`/orders`, `/invoices`, `/crm`, `/cfo`, `/forecast`, `/chem`, `/journal`, …).          |
| `src/components/one-radar/`  | 53 component files (~7,600 lines): `shell.tsx` (auth gate + navigation), `home.tsx`, `kit.tsx`, dialogs, icons and the `adminapp`, `chemapp`, `crmradar`, `finmis`, `invapp`, `tradeops` view families. |
| `src/lib/one-radar/`         | ~3,300 lines of business logic ported from `public/one-radar.html` (`core`, `reference`, `finance`, `inv`, `crm`, `chem`, `charts`, `snapshot`) plus the workspace store `ws.tsx` (session, polling, mutations, chat). |
| `public/one-radar.html`      | Legacy single-file application: demo-data seed source for the API and porting reference. **No longer served or rendered as UI.**        |
| `backend/main.py`            | FastAPI health, auth, AI chat, collection/record CRUD, order file attachments, and teammate-profile endpoints; database initialization and one-time example-data seeding. |
| `backend/main.py` chat routes | Server-side NVIDIA NIM chat proxy. The API key is read from the API container environment and is never sent to the browser.              |
| `backend/requirements.txt`   | FastAPI, Uvicorn, and psycopg 3 dependencies for the API image.                                                                          |
| `Dockerfile`                 | Multi-stage app and API images. The API image includes `public/one-radar.html` as its initial data seed source.                          |
| `compose.yaml`               | App, API, PostgreSQL, health checks, ports, and named volumes.                                                                           |
| `src/components/ui`          | shadcn/Radix React UI primitives; still not imported by the One Radar views (they use `components/one-radar/kit.tsx`).                   |
| `docs/architecture-audit.md` | Original Phase 1 UI inventory and migration proposal — superseded by the completed React port (see its status note).                    |

One Radar's screens are real TanStack URLs (`/`, `/orders`, `/invoices`, …) served by
file-based routes and React components — there is no iframe and no in-page view switcher
(`grep -r iframe src/` returns nothing). The legacy single-file HTML application is kept
in the repository only as the demo seed and porting reference described below.

## Runtime and ports

`docker compose up --build` runs three services:

| Service | Container port |     Host binding | Notes                                                                           |
| ------- | -------------: | ---------------: | ------------------------------------------------------------------------------- |
| `app`   |           3000 | `127.0.0.1:3014` | Bun/Vite development server. The source tree is bind-mounted for local editing. |
| `api`   |           3001 | `127.0.0.1:3015` | FastAPI/Uvicorn. Health check is `GET /health`; OpenAPI UI is `/docs`.          |
| `db`    |           5432 |    Not published | PostgreSQL 17 Alpine, reachable to Compose services as `db:5432`.               |

PostgreSQL data lives in the named `postgres_data` volume. `docker compose down` preserves it. `docker compose down -v` removes the volume and its records and should be treated as destructive.

## Data model and seed behavior

The API stores generic records in `app_records`:

| Column       | Type          | Meaning                                                    |
| ------------ | ------------- | ---------------------------------------------------------- |
| `collection` | `text`        | Logical entity, such as `orders`, `buyers`, or `settings`. |
| `id`         | `text`        | Record ID, unique within a collection.                     |
| `data`       | `jsonb`       | Entire application record.                                 |
| `updated_at` | `timestamptz` | Last API insert/update time.                               |

The primary key is `(collection, id)`. A separate `app_meta` table stores the `demo_seed_v1` marker.

At first API startup, the backend reads the `demo` JSON embedded in `public/one-radar.html`. It inserts examples into collections that are empty, marks example records in their JSON, and records the seed marker. This is a one-time initialization; it does not continuously merge updated demo data. The React port deliberately has **no in-browser demo fallbacks** (`src/lib/one-radar/crm.ts`, `finance.ts`): views render empty states instead, so any visible example row came from PostgreSQL — records marked `example: true` in their JSON are seed data.

Business data is stored in PostgreSQL. UI preferences use `localStorage`; authenticated session state is held by the API in an HttpOnly cookie.

## REST API contract

The browser uses same-origin paths such as `/api/collections` and `/api/chat/status`. In Docker Compose, the Vite app proxies `/api` and `/health` to the FastAPI service at `http://api:3001`. The API is also published on `http://localhost:3015` for local diagnostics and the live integration smoke test.

| Method and path                                    | Behavior                                                                                                                          |
| -------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| `GET /health`                                      | Performs a database `SELECT 1`; returns `{ "ok": true }` when DB access works.                                                    |
| `GET /api/collections`                             | Lists collection names present in records.                                                                                        |
| `GET /api/collections/{collection}`                | Lists `{id, data}` records in ID order.                                                                                           |
| `POST /api/collections/{collection}`               | Creates/upserts a record whose JSON body includes `id`.                                                                           |
| `GET /api/collections/{collection}/{record_id}`    | Reads one record; returns `exists: false` if absent. The record ID route accepts nested path segments, including `settings/main`. |
| `PUT /api/collections/{collection}/{record_id}`    | Replaces/upserts one record and sets the JSON `id` to the path ID.                                                                |
| `PATCH /api/collections/{collection}/{record_id}`  | Merges JSON fields into an existing record (or creates it).                                                                       |
| `DELETE /api/collections/{collection}/{record_id}` | Deletes one record.                                                                                                               |
| `DELETE /api/collections/{collection}`             | Deletes every record in a collection.                                                                                             |
| `POST /api/files`                                  | Stores an order attachment (PDF or image, up to 20 MB) in PostgreSQL. Raw bytes form the body; `Content-Type` and `X-File-Name` describe the file. Returns `{id, contentType, sizeBytes}`. |
| `GET /api/files/{file_id}`                         | Streams a stored attachment inline with its content type and filename; 404 after deletion. Requires a session.                     |
| `DELETE /api/files/{file_id}`                      | Removes a stored attachment. Requires a session.                                                                                  |
| `POST /api/users/profiles`                         | Resolves `{ids}` to `{id: {name, role}}` for activity logs; any signed-in user may call it, private fields are never returned.     |

Collections are restricted to letters, digits, underscore, and hyphen. The API validates that a record body is a JSON object, but does not validate collection-specific schemas or business rules.

## Authentication and authorization

The API owns sign-in. First-run setup creates the initial Admin only while no user exists. Passwords use PBKDF2-HMAC-SHA256; legacy browser-created SHA-256 hashes are upgraded after a successful login. Login issues a random, HttpOnly, SameSite=Strict session cookie; PostgreSQL stores only a hash of the session token. The browser no longer stores a trusted role or session in `localStorage`. Session identity and active status are checked against the database on protected API calls.

Self-signup creates an inactive Sales access request. An Admin must review the request and approve it with the correct role in Team before the account can sign in. Password recovery is Admin-mediated: a request appears on the user's Team row, and an Admin can set a temporary password to communicate out of band. There is no email delivery or self-service reset link configured.

All collection CRUD and AI chat requests require a valid session. FastAPI enforces Admin-only user management and Admin/Finance access to finance collections. User-list responses omit password hashes and salts. These are collection-level permissions: fields inside shared records such as orders remain visible to users allowed to access those collections, and business schemas/rules are not yet enforced by the API. Deploy behind HTTPS so session cookies use the Secure flag.

## Workspace store and synchronisation

`WorkspaceProvider` / `useWS()` in `src/lib/one-radar/ws.tsx` replaces the adapter that
used to live at the end of `public/one-radar.html`. It exposes session, the record state
`S`, `save()`, `remove()`, `saveSettings()`, toasts, profile resolution, file upload and
the chat client to every view. The Vite dev server forwards same-origin `/api` paths to
FastAPI (`API_PROXY_TARGET`, default `http://127.0.0.1:3001`).

- Once a session exists, it polls `GET /api/collections/{name}` for every declared
  collection every **2 seconds** (`setInterval(poll, 2000)`), mirroring the legacy
  `startDataSync` semantics against the same REST contract.
- A failed poll keeps the previous rows until the next poll; a `401` response signs the
  user out.
- `save()` writes a record with `PUT`; `remove()` uses `DELETE`.
- `settings/main` is read and written through the composite `settings/main` path.
- Chat availability is checked with `GET /api/chat/status`; turns post to `POST /api/chat`.
- React views read everything through `useWS()`; the ₹/$ display toggle (`cur`) is
  client state held alongside the data.

This preserves the polling model rather than a push-based subscription: each browser
fetches full collection lists repeatedly; large collections will increase API and
database load. There is no pagination, filtering, or server-side incremental update
protocol.

## NVIDIA chatbot integration

The chat widget checks `GET /api/chat/status`. If NVIDIA is configured, it sends chat turns to `POST /api/chat`; FastAPI forwards the configured model and conversation to NVIDIA's OpenAI-compatible chat-completions endpoint. The browser never receives the API key. The model is configurable with `NVIDIA_MODEL`.

The frontend includes recent chat history and a generated snapshot of current One Radar data with each request. That snapshot may contain buyer, order, cash, invoice, and compliance details; those messages are sent to NVIDIA for inference. The current NVIDIA path waits for the full response (it does not stream tokens) and does not provide live web search or browser-side data tools. Specialist AI features that still depend on the previous Claude host integration are outside this chatbot integration.

## Business logic boundary

Calculations, form validation, role visibility, order-stage gates, and most business rules execute in client-side TypeScript — `src/lib/one-radar/*` plus the view components, ported verbatim from the single-file app. The API treats records as generic JSON and does not enforce such rules. This means:

- Direct API clients can bypass UI validations and stage/role restrictions.
- A value shown by the browser should not be treated as server-validated accounting or compliance output.
- The UI still hides some screens based on role, but API access checks are also enforced server-side.

Cross-origin CORS middleware has been removed; the browser uses the same-origin app proxy. Compose binds the API to host loopback for local development; do not expose this configuration to a shared network or the public internet as-is. Production must route the app and API through HTTPS and a same-origin gateway.

## Starting and operating locally

```sh
cp .env.example .env
# Set POSTGRES_PASSWORD and NVIDIA_API_KEY in .env.
docker compose up --build -d
```

Keep the NVIDIA key in the local `.env` file only. `.env` is ignored by Git; `.env.example` contains an empty placeholder. The key pasted into chat should be revoked and replaced before use.

Open:

- App: <http://localhost:3014>
- API health: <http://localhost:3015/health>
- Interactive API docs: <http://localhost:3015/docs>

Useful checks:

```sh
docker compose ps
docker compose logs -f app api db
curl http://localhost:3015/health
```

## Automated verification

The repository has three levels of checks:

1. **FastAPI route/handler contract tests** use a database double to check nested settings routing, collection CRUD/patch behavior, and invalid collection handling:

   ```sh
   python -m pip install -r backend/requirements-test.txt
   pytest -q backend/test_api_contract.py
   ```

2. **Frontend adapter tests** use a mocked REST transport to check the URL/method/body sent by the adapter and the snapshot shape passed to the UI:

   ```sh
   bun run test
   ```

3. **Live integration smoke test** checks API health, signs in with a test account, reads an existing collection, exercises frontend-adapter `PUT`/poll/`DELETE` against a random temporary collection, and checks the nested `settings/main` endpoint. It deletes the temporary collection in a `finally` cleanup:

   ```sh
   docker compose up --build -d
   ONE_RADAR_TEST_EMAIL=admin@example.com ONE_RADAR_TEST_PASSWORD='your-password' bun run test:live-integration
   ```

The NVIDIA route contract test mocks the upstream completion and verifies that the key stays server-side. A real model request still needs a valid NVIDIA key and outbound network access from the API container.

The live smoke test must run while the app and API are reachable. A successful frontend build or mocked test does not prove live PostgreSQL persistence. As of this document, route/handler and adapter mocks pass, and the production build passes; a live container-backed round-trip remains to be run in the user's Docker environment.

## Related documentation

- [Business workflow and acceptance checklist](one-radar-workflow.md)
- [Page inventory and migration plan](architecture-audit.md)
