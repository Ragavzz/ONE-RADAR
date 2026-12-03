"""One Radar API — application entrypoint.

Structure (production layout, one concern per module):

  config.py            environment settings
  core/db.py           connection pool + schema
  core/security.py     sessions, password hashing, role gates
  core/audit.py        audit trail middleware (every mutating request)
  core/rate_limit.py   per-IP sliding-window rate limiting
  models/              one module per collection: its storage policy
  routers/             one module per domain: its endpoints
  main.py (this file)  FastAPI app factory wiring it all together

The HTTP contract (paths, status codes, response shapes, error messages) is
unchanged from the pre-split single file: the React workspace store polls
/api/collections/{collection} every two seconds and depends on it.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from core import audit, db, rate_limit
from routers import ALL_ROUTERS

# Structured-ish logging: one line per request, plus the audit trail.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("one-radar")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.open_pool()
    db.initialize_database()
    yield
    db.close_pool()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Tidy File Inspector API",
        description="REST API for app collections stored in PostgreSQL.",
        version="1.0.0",
        lifespan=lifespan,
    )

    # Audit trail: record every mutating request after the response.
    app.add_middleware(audit.AuditMiddleware)

    # Rate limiting: applied to every request before it reaches a router.
    @app.middleware("http")
    async def _rate_limit_middleware(request: Request, call_next):
        try:
            rate_limit.check(request)
        except HTTPException as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
                headers=exc.headers or {},
            )
        return await call_next(request)

    for router in ALL_ROUTERS:
        app.include_router(router)

    # Legacy/compatibility blob streaming route
    @app.get("/_blob/{file_id:path}")
    def _blob_download(file_id: str, request: Request):
        from routers.files import download_file
        return download_file(file_id, request)

    # --- request logging ------------------------------------------------------
    @app.middleware("http")
    async def _log_request(request: Request, call_next):
        response = await call_next(request)
        log.info(
            "%s %s -> %s ip=%s",
            request.method,
            request.url.path,
            response.status_code,
            audit._client_ip(request),  # noqa: SLF001
        )
        return response

    # --- global error handler: never leak stack traces ------------------------
    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception):  # noqa: BLE001
        if isinstance(exc, (HTTPException, JSONResponse)):
            raise exc
        log.exception("unhandled %s %s: %s", request.method, request.url.path, exc)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
        )

    return app


app = create_app()
