"""FastAPI collection API contract tests without requiring a running database."""

from __future__ import annotations

import importlib.util
import asyncio
import os
import sys
import types
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from starlette.routing import Match
from starlette.types import Scope


# The route contract tests use a DB double. Keep the backend importable on a
# developer machine where the optional PostgreSQL driver is only in Docker.
if importlib.util.find_spec("psycopg") is None:
    psycopg = types.ModuleType("psycopg")
    psycopg.connect = lambda *args, **kwargs: None  # type: ignore[attr-defined]
    psycopg.Connection = Any  # type: ignore[attr-defined]
    rows = types.ModuleType("psycopg.rows")
    rows.dict_row = object()  # type: ignore[attr-defined]
    types_module = types.ModuleType("psycopg.types")
    json_module = types.ModuleType("psycopg.types.json")
    json_module.Jsonb = lambda value: value  # type: ignore[attr-defined]
    sys.modules.update(
        {
            "psycopg": psycopg,
            "psycopg.rows": rows,
            "psycopg.types": types_module,
            "psycopg.types.json": json_module,
        }
    )

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")
import main  # noqa: E402
from core import db as core_db  # noqa: E402
from core import security as core_security  # noqa: E402
from routers import collections as collections_router  # noqa: E402
from routers import chat as chat_router  # noqa: E402
from routers import files as files_router  # noqa: E402
import config  # noqa: E402
from routers import profiles as profiles_router  # noqa: E402


class Cursor:
    def __init__(self, rows: list[dict[str, Any]] | None = None, rowcount: int = 0):
        self.rows = rows or []
        self.rowcount = rowcount

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class MemoryDatabase:
    def __init__(self):
        self.records: dict[tuple[str, str], dict[str, Any]] = {}
        self.files: dict[str, dict[str, Any]] = {}

    def connect(self):
        return MemoryConnection(self)


class MemoryConnection:
    def __init__(self, db: MemoryDatabase):
        self.db = db

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return self

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> Cursor:
        sql = " ".join(query.split())
        if sql.startswith("SELECT 1"):
            return Cursor([{"?column?": 1}])
        if "SELECT DISTINCT collection" in sql:
            names = sorted({collection for collection, _ in self.db.records})
            return Cursor([{"collection": name} for name in names])
        if sql.startswith("SELECT id, data FROM app_records WHERE collection = %s ORDER BY id"):
            collection = params[0]
            rows = [
                {"id": record_id, "data": value}
                for (name, record_id), value in sorted(self.db.records.items())
                if name == collection
            ]
            return Cursor(rows)
        if sql.startswith("SELECT id, data FROM app_records WHERE collection = %s AND id = %s"):
            collection, record_id = params
            value = self.db.records.get((collection, record_id))
            return Cursor([{"id": record_id, "data": value}] if value is not None else [])
        if sql.startswith("INSERT INTO app_records"):
            collection, record_id, value = params
            value = getattr(value, "obj", value)
            if "data = app_records.data || EXCLUDED.data" in sql:
                value = {**self.db.records.get((collection, record_id), {}), **value}
            self.db.records[(collection, record_id)] = value
            return Cursor([{"id": record_id, "data": value}])
        if sql.startswith("UPDATE app_records"):
            return Cursor()
        if sql.startswith("DELETE FROM app_records WHERE collection = %s AND id = %s"):
            collection, record_id = params
            deleted = self.db.records.pop((collection, record_id), None)
            return Cursor(rowcount=1 if deleted is not None else 0)
        if sql.startswith("DELETE FROM app_records WHERE collection = %s"):
            collection = params[0]
            keys = [key for key in self.db.records if key[0] == collection]
            for key in keys:
                del self.db.records[key]
            return Cursor(rowcount=len(keys))
        if sql.startswith("INSERT INTO app_files"):
            file_id, filename, content_type, size_bytes, owner_id, data = params
            self.db.files[file_id] = {
                "filename": filename,
                "content_type": content_type,
                "data": bytes(data),
            }
            return Cursor([{"id": file_id}])
        if sql.startswith("SELECT filename, content_type, data FROM app_files WHERE id = %s") or sql.startswith("SELECT filename, content_type, data, owner_id FROM app_files WHERE id = %s"):
            stored = self.db.files.get(params[0])
            if stored and "owner_id" not in stored:
                stored = {**stored, "owner_id": None}
            return Cursor([stored] if stored else [])
        if sql.startswith("SELECT owner_id FROM app_files WHERE id = %s"):
            stored = self.db.files.get(params[0])
            return Cursor([{"owner_id": stored.get("owner_id")}] if stored else [])
        if sql.startswith("DELETE FROM app_files WHERE id = %s"):
            deleted = self.db.files.pop(params[0], None)
            return Cursor(rowcount=1 if deleted is not None else 0)
        if "collection = 'users' AND id = ANY(%s)" in sql:
            ids = params[0]
            rows = [
                {"id": record_id, "data": value}
                for (collection, record_id), value in sorted(self.db.records.items())
                if collection == "users" and record_id in ids
            ]
            return Cursor(rows)
        raise AssertionError(f"Unhandled SQL in API test double: {sql}")


def route_for(method: str, path: str):
    scope: Scope = {
        "type": "http", "http_version": "1.1", "method": method,
        "path": path, "raw_path": path.encode(), "root_path": "", "scheme": "http",
        "query_string": b"", "headers": [], "client": ("test", 1), "server": ("test", 80),
    }
    pending = list(main.app.routes)
    while pending:
        route = pending.pop(0)
        if not hasattr(route, "matches"):
            continue
        if route.matches(scope)[0] is not Match.FULL:
            continue
        if hasattr(route, "endpoint"):
            return route
        # FastAPI >= 0.162 keeps include_router() results as lazy
        # _IncludedRouter wrappers; the concrete APIRoutes (with the include
        # prefix already applied) live on the wrapper's original_router.
        inner = getattr(route, "original_router", None) or getattr(route, "routes", None)
        pending = list(getattr(inner, "routes", inner if isinstance(inner, list) else []) or []) + pending
    raise AssertionError(f"No route matched {method} {path}")


@pytest.fixture(autouse=True)
def use_memory_db(monkeypatch):
    db = MemoryDatabase()
    monkeypatch.setattr(core_db, "connect", db.connect)
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "admin", "role": "Admin"})


REQUEST = object()


def test_settings_main_nested_id_route_and_round_trip():
    assert route_for("PUT", "/api/collections/settings/main").endpoint is collections_router.put_record
    assert route_for("GET", "/api/collections/settings/main").endpoint is collections_router.get_record
    assert collections_router.put_record("settings", "main", REQUEST, {"fx": 84.5}) == {
        "id": "main", "data": {"fx": 84.5, "id": "main"}
    }
    assert collections_router.get_record("settings", "main", REQUEST) == {
        "id": "main", "data": {"fx": 84.5, "id": "main"}, "exists": True
    }


def test_collection_crud_and_patch_merge():
    assert route_for("POST", "/api/collections/it_records").endpoint is collections_router.create_record
    assert collections_router.create_record("it_records", REQUEST, {"id": "record-1", "name": "First"}) == {
        "id": "record-1", "data": {"id": "record-1", "name": "First"}
    }
    assert collections_router.patch_record("it_records", "record-1", REQUEST, {"status": "updated"}) == {
        "id": "record-1", "data": {"id": "record-1", "name": "First", "status": "updated"}
    }
    assert collections_router.list_records("it_records", REQUEST) == [
        {"id": "record-1", "data": {"id": "record-1", "name": "First", "status": "updated"}}
    ]
    assert collections_router.delete_record("it_records", "record-1", REQUEST) == {"ok": True}
    assert collections_router.get_record("it_records", "record-1", REQUEST) == {"id": "record-1", "exists": False}


def test_invalid_collection_is_rejected():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as err:
        collections_router.list_records("bad name", REQUEST)
    assert err.value.status_code == 400


def test_nvidia_chat_proxy_forwards_messages_without_exposing_key(monkeypatch):
    monkeypatch.setattr(config, "GROQ_API_KEY", "")
    monkeypatch.setattr(config, "NVIDIA_API_KEY", "unit-test-secret")
    captured = {}

    class UpstreamResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b'{"model":"test-model","choices":[{"message":{"content":"Hello from NVIDIA"}}],"usage":{"total_tokens":8}}'

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["auth"] = request.get_header("Authorization")
        captured["payload"] = __import__("json").loads(request.data)
        captured["timeout"] = timeout
        return UpstreamResponse()

    monkeypatch.setattr(chat_router.urllib.request, "urlopen", fake_urlopen)
    response = chat_router.chat(
        chat_router.ChatRequest(
            messages=[chat_router.ChatMessage(role="user", content="Hi")]
        ), REQUEST
    )

    assert response == {
        "text": "Hello from NVIDIA",
        "model": "test-model",
        "usage": {"total_tokens": 8},
    }
    assert captured["url"] == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert captured["auth"] == "Bearer unit-test-secret"
    assert captured["payload"]["model"] == config.NVIDIA_MODEL
    assert captured["payload"]["messages"] == [{"role": "user", "content": "Hi"}]
    assert captured["timeout"] == 60


def test_nvidia_chat_requires_server_key(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(config, "GROQ_API_KEY", "")
    monkeypatch.setattr(config, "NVIDIA_API_KEY", "")
    with pytest.raises(HTTPException) as err:
        chat_router.chat(chat_router.ChatRequest(messages=[chat_router.ChatMessage(role="user", content="Hi")]), REQUEST)
    assert err.value.status_code == 503


class UploadRequestDouble:
    def __init__(self, headers: dict[str, str] | None = None, body: bytes = b""):
        self.headers = {key.lower(): value for key, value in (headers or {}).items()}
        self._body = body

    async def body(self) -> bytes:
        return self._body


def test_file_upload_download_and_delete_round_trip():
    from fastapi import HTTPException

    assert route_for("POST", "/api/files").endpoint is files_router.upload_file
    assert route_for("GET", "/api/files/f-abc123").endpoint is files_router.download_file
    assert route_for("DELETE", "/api/files/f-abc123").endpoint is files_router.delete_file

    pdf = b"%PDF-1.4 minimal export scan"
    created = asyncio.run(
        files_router.upload_file(
            UploadRequestDouble(
                {"Content-Type": "application/pdf", "X-File-Name": quote("LC scan.pdf")}, pdf
            )
        )
    )
    file_id = created["id"]
    assert file_id.startswith("f-")
    assert created == {
        "id": file_id,
        "contentType": "application/pdf",
        "sizeBytes": len(pdf),
    }

    response = files_router.download_file(file_id, REQUEST)
    assert response.body == pdf
    assert response.media_type == "application/pdf"
    assert 'filename="LC_scan.pdf"' in response.headers["content-disposition"]

    assert files_router.delete_file(file_id, REQUEST) == {"ok": True}
    with pytest.raises(HTTPException) as missing:
        files_router.download_file(file_id, REQUEST)
    assert missing.value.status_code == 404


def test_file_upload_rejects_unsupported_and_oversized(monkeypatch):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as unsupported:
        asyncio.run(
            files_router.upload_file(UploadRequestDouble({"Content-Type": "text/plain"}, b"nope"))
        )
    assert unsupported.value.status_code == 415

    monkeypatch.setattr(config, "MAX_FILE_BYTES", 8)
    with pytest.raises(HTTPException) as oversized:
        asyncio.run(
            files_router.upload_file(UploadRequestDouble({"Content-Type": "application/pdf"}, b"123456789"))
        )
    assert oversized.value.status_code == 413


def test_user_profiles_resolve_names_without_private_fields():
    db = core_db.connect().db
    db.records[("users", "u-asha")] = {
        "id": "u-asha", "name": "Asha", "role": "Admin", "hash": "h", "salt": "s",
    }
    db.records[("users", "u-vikram")] = {
        "id": "u-vikram", "name": "Vikram", "role": "Sales", "hash": "h", "salt": "s",
    }

    assert route_for("POST", "/api/users/profiles").endpoint is profiles_router.user_profiles
    profiles = profiles_router.user_profiles(
        profiles_router.ProfilesInput(ids=["u-asha", "u-vikram", "ghost"]), REQUEST
    )

    assert profiles["u-asha"] == {"id": "u-asha", "name": "Asha", "role": "Admin"}
    assert profiles["u-vikram"]["name"] == "Vikram"
    assert "ghost" not in profiles
    assert all("hash" not in profile and "salt" not in profile for profile in profiles.values())


def test_server_side_role_enforcement_sec18(monkeypatch):
    from fastapi import HTTPException

    # Non-admin user (Viewer / Sales)
    sales_user = {"id": "u-sales", "role": "Sales"}
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: sales_user)

    # SEC18: Attempting to write to protected collections as non-admin must raise 403 Forbidden
    with pytest.raises(HTTPException) as err_users:
        collections_router.create_record("users", REQUEST, {"id": "u-bad", "name": "Hacker"})
    assert err_users.value.status_code == 403

    with pytest.raises(HTTPException) as err_roles:
        collections_router.create_record("roles", REQUEST, {"id": "role-hacked", "name": "Super"})
    assert err_roles.value.status_code == 403

    with pytest.raises(HTTPException) as err_settings:
        collections_router.put_record("settings", "main", REQUEST, {"id": "main", "iec": "999"})
    assert err_settings.value.status_code == 403

    with pytest.raises(HTTPException) as err_ledger:
        collections_router.create_record("ledger", REQUEST, {"id": "entry-1", "amount": 1000})
    assert err_ledger.value.status_code == 403

    # Admin user can write
    admin_user = {"id": "u-admin", "role": "Admin"}
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: admin_user)
    created = collections_router.create_record("users", REQUEST, {"id": "u-good", "name": "Good User"})
    assert created["id"] == "u-good"

