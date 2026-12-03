"""UN Comtrade integration tests: upstream client, normalisation, upsert
dedupe, unit-value rules, and the market-radar router contract.

No network and no database required: the upstream transport is replaced by a
scripted double (the same seam the NVIDIA chat tests use) and the store runs
against a tiny in-memory connection.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.routing import Match
from starlette.types import Scope

# Captured before the psycopg stub below is installed into sys.modules.
REAL_PSYCOPG = importlib.util.find_spec("psycopg") is not None
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

# Keep the backend importable without the PostgreSQL driver (mirrors
# test_api_contract.py).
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
from core import buyer_benchmark, comtrade, comtrade_store, db as core_db  # noqa: E402
from core import security as core_security  # noqa: E402
from routers import buyer_benchmark as buyer_benchmark_router, market_radar  # noqa: E402
import config  # noqa: E402


# --- doubles ---------------------------------------------------------------

class Cursor:
    def __init__(self, rows: list[dict[str, Any]] | None = None, rowcount: int = 0):
        self.rows = rows or []
        self.rowcount = rowcount

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class FakeTradeConnection:
    """In-memory stand-in for comtrade_trades / comtrade_sync_state."""

    def __init__(self):
        self.trades: dict[tuple[str, ...], dict[str, Any]] = {}
        self.sync: dict[str, dict[str, Any]] = {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> Cursor:
        flat = " ".join(sql.split())
        if flat.startswith("INSERT INTO comtrade_trades"):
            row = dict(zip(comtrade_store._INSERT_COLUMNS, params))
            natural = tuple(str(row[c]) for c in comtrade_store._NATURAL_KEY)
            if natural in self.trades:
                merged = {**self.trades[natural], **row}
                merged["updated_at"] = "updated"
                self.trades[natural] = merged  # upsert, not duplicate
            else:
                row["fetched_at"] = "fetched"
                self.trades[natural] = row
            return Cursor(rowcount=1)
        if flat.startswith("INSERT INTO comtrade_sync_state VALUES" ) or "INSERT INTO comtrade_sync_state" in flat:
            if "DO UPDATE SET last_error" in flat:
                key = params[0]
                self.sync.setdefault(key, {})["last_error"] = params[-1]
            else:
                key = params[0]
                entry = self.sync.setdefault(key, {})
                entry.update(
                    {
                        "slice_key": key,
                        "last_period": params[6],
                        "last_synced_at": params[7],
                        "last_synced_by": params[8],
                        "record_count": entry.get("record_count", 0) + (params[9] or 0),
                        "last_error": None,
                    }
                )
            return Cursor(rowcount=1)
        raise AssertionError(f"Unhandled SQL in comtrade test double: {flat[:120]}")


def sample_record(**overrides: Any) -> dict[str, Any]:
    record = {
        "datasetCode": "CXM6991562023HS",
        "typeCode": "C",
        "freqCode": "A",
        "period": "2023",
        "refYear": 2023,
        "refMonth": 52,
        "reporterCode": 699,
        "reporterDesc": "India",
        "flowCode": "M",
        "flowDesc": "Import",
        "partnerCode": 156,
        "partnerDesc": "China",
        "partner2Code": 0,
        "classificationCode": "HS",
        "cmdCode": "291533",
        "cmdDesc": "Butan-1-ol (n-butyl alcohol)",
        "aggrLevel": 6,
        "isLeaf": 1,
        "customsCode": "C00",
        "customsDesc": "General trade",
        "motCode": 0,
        "qtyUnitCode": 8,
        "qtyUnitAbbr": "kg",
        "qty": 1_000_000.0,
        "netWgt": 1_000_000.0,
        "grossWgt": 1_100_000.0,
        "cifValue": 1_250_000.0,
        "fobValue": None,
        "primaryValue": 1_250_000.0,
        "isAggregate": 0,
    }
    record.update(overrides)
    return record


def payload_with(records: list[dict[str, Any]], count: int | None = None) -> bytes:
    return json.dumps({"data": records, "count": count if count is not None else len(records)}).encode()


class ScriptedHttp:
    """Upstream double: maps (status, body) responses to a call log."""

    def __init__(self, *responses: tuple[int, bytes]):
        self.responses = list(responses)
        self.calls: list[str] = []
        self.headers: list[dict[str, str]] = []

    def __call__(self, url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
        self.calls.append(url)
        self.headers.append(headers)
        if not self.responses:
            raise AssertionError("ScriptedHttp ran out of responses")
        return self.responses.pop(0)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    """Isolate config, cache and throttle between tests."""
    monkeypatch.setattr(config, "COMTRADE_PRIMARY_API_KEY", "primary-secret-key")
    monkeypatch.setattr(config, "COMTRADE_SECONDARY_API_KEY", "secondary-secret-key")
    monkeypatch.setattr(config, "COMTRADE_KEY_MODE", "fallback")
    monkeypatch.setattr(config, "COMTRADE_SECONDARY_ON_RATE_LIMIT", False)
    monkeypatch.setattr(config, "COMTRADE_TIMEOUT_SECONDS", 5)
    monkeypatch.setattr(config, "COMTRADE_MAX_RETRIES", 1)
    monkeypatch.setattr(config, "COMTRADE_MIN_REQUEST_INTERVAL", 0.0)
    monkeypatch.setattr(config, "COMTRADE_CACHE_TTL_SECONDS", 3600)
    comtrade._response_cache.clear()
    buyer_benchmark._benchmark_cache.clear()
    yield


@pytest.fixture
def fake_conn():
    return FakeTradeConnection()


# --- normalisation & unit value ---------------------------------------------


def test_normalize_record_maps_published_fields_and_computes_unit_value():
    row = comtrade.normalize_record(sample_record())
    assert row["source"] == "UN Comtrade"
    assert row["cmd_code"] == "291533"
    assert row["cmd_desc"] == "Butan-1-ol (n-butyl alcohol)"
    assert row["reporter_code"] == "699" and row["reporter_name"] == "India"
    assert row["partner_code"] == "156" and row["partner_name"] == "China"
    assert row["flow_code"] == "M" and row["flow_desc"] == "Import"
    assert row["period"] == "2023" and row["ref_year"] == 2023
    assert row["trade_value_usd"] == 1_250_000.0
    assert row["qty"] == 1_000_000.0 and row["qty_unit"] == "kg" and row["qty_unit_code"] == "8"
    assert row["net_wgt_kg"] == 1_000_000.0
    assert row["currency"] == "USD"
    # 1,250,000 USD / 1,000,000 kg * 1000 = 1,250 US$/t
    assert row["unit_value_usd_per_t"] == 1250.0
    assert row["unit_value_basis"] == "trade_value/net_weight"
    assert row["cif_value_usd"] == 1_250_000.0 and row["fob_value_usd"] is None


def test_unit_value_not_computed_for_missing_or_invalid_weights():
    # Missing net weight
    row = comtrade.normalize_record(sample_record(netWgt=None, qty=None))
    assert row["unit_value_usd_per_t"] is None
    assert row["unit_value_basis"] == "missing_net_weight"
    # Zero net weight
    row = comtrade.normalize_record(sample_record(netWgt=0))
    assert row["unit_value_usd_per_t"] is None
    assert row["unit_value_basis"] == "invalid_net_weight"
    # Missing trade value
    row = comtrade.normalize_record(sample_record(primaryValue=None, cifValue=None))
    assert row["unit_value_usd_per_t"] is None
    assert row["unit_value_basis"] == "missing_trade_value"


def test_normalize_monthly_record_and_missing_descriptions():
    row = comtrade.normalize_record(
        sample_record(freqCode="M", period="202405", refYear=2024, refMonth=5,
                      reporterDesc=None, partnerDesc=None, cmdDesc=None, qtyUnitAbbr=None)
    )
    assert row["period"] == "202405"
    assert row["freq_code"] == "M"
    assert row["ref_month"] == 5
    assert row["reporter_name"] is None and row["cmd_desc"] is None


# --- upstream client ---------------------------------------------------------


def test_successful_fetch_uses_documented_endpoint_and_parameters(monkeypatch):
    http = ScriptedHttp((200, payload_with([sample_record()])))
    monkeypatch.setattr(comtrade, "_http_get", http)
    payload = comtrade.fetch_final_data(
        period="2023", reporter_code="699", cmd_code="291533", flow_code="M", partner_code="156"
    )
    assert payload["count"] == 1
    parsed = urlparse(http.calls[0])
    assert parsed.scheme == "https"
    assert parsed.netloc == "comtradeapi.un.org"
    assert parsed.path == "/data/v1/get/C/A/HS"
    query = parse_qs(parsed.query)
    assert query["reporterCode"] == ["699"]
    assert query["period"] == ["2023"]
    assert query["cmdCode"] == ["291533"]
    assert query["flowCode"] == ["M"]
    assert query["partnerCode"] == ["156"]
    assert query["format"] == ["JSON"]
    assert "subscription-key" not in query
    assert http.headers[0]["Ocp-Apim-Subscription-Key"] == "primary-secret-key"


def test_benchmark_endpoint_uses_total_partner2_and_transport_filters(monkeypatch):
    http = ScriptedHttp((200, payload_with([sample_record(freqCode="M", period="202401")])))
    monkeypatch.setattr(comtrade, "_http_get", http)
    comtrade.fetch_final_data(
        period="202401", reporter_code="699", cmd_code="291533", flow_code="M",
        partner_code="156", partner2_code="0", mot_code="0", freq_code="M",
    )
    query = parse_qs(urlparse(http.calls[0]).query)
    assert query["reporterCode"] == ["699"]
    assert query["partnerCode"] == ["156"]
    assert query["partner2Code"] == ["0"]
    assert query["motCode"] == ["0"]


def test_un_comtrade_api_key_environment_variable_is_supported(monkeypatch):
    monkeypatch.setattr(config, "COMTRADE_PRIMARY_API_KEY", "legacy-primary")
    monkeypatch.setattr(config, "COMTRADE_SECONDARY_API_KEY", "")
    monkeypatch.setattr(config, "UN_COMTRADE_API_KEY", "un-env-key")
    http = ScriptedHttp((200, payload_with([sample_record()])))
    monkeypatch.setattr(comtrade, "_http_get", http)
    comtrade.fetch_final_data(period="2023", reporter_code="699", cmd_code="291533", flow_code="M")
    assert http.headers[0]["Ocp-Apim-Subscription-Key"] == "un-env-key"
    assert "legacy-primary" not in http.calls[0]


def test_public_preview_used_without_key(monkeypatch):
    monkeypatch.setattr(config, "COMTRADE_PRIMARY_API_KEY", "")
    monkeypatch.setattr(config, "COMTRADE_SECONDARY_API_KEY", "")
    monkeypatch.setattr(config, "UN_COMTRADE_API_KEY", "")
    http = ScriptedHttp((200, payload_with([sample_record()])))
    monkeypatch.setattr(comtrade, "_http_get", http)
    comtrade.fetch_final_data(period="2023", reporter_code="842", cmd_code="090111", flow_code="M")
    parsed = urlparse(http.calls[0])
    assert parsed.path == "/public/v1/preview/C/A/HS"
    assert "subscription-key" not in parse_qs(parsed.query)
    assert "Ocp-Apim-Subscription-Key" not in http.headers[0]


def test_invalid_parameters_rejected_before_any_upstream_call(monkeypatch):
    http = ScriptedHttp()
    monkeypatch.setattr(comtrade, "_http_get", http)
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.fetch_final_data(
            period="2023", reporter_code="699", cmd_code="not-a-code", flow_code="M"
        )
    assert err.value.status == 400
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.fetch_final_data(
            period="202313", reporter_code="699", cmd_code="291533", flow_code="M"
        )
    assert err.value.status == 400
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.fetch_final_data(
            period="2023", reporter_code="699", cmd_code="291533", flow_code="Z"
        )
    assert err.value.status == 400
    assert http.calls == []


def test_invalid_api_key_falls_back_to_secondary_then_fails_safely(monkeypatch):
    http = ScriptedHttp((401, b'{"message": "Invalid key"}'), (401, b'{"message": "Invalid key"}'))
    monkeypatch.setattr(comtrade, "_http_get", http)
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.fetch_final_data(
            period="2023", reporter_code="699", cmd_code="291533", flow_code="M"
        )
    assert err.value.status == 502
    assert err.value.kind == "auth"
    # Both configured keys were tried, and the message never contains either.
    assert len(http.calls) == 2
    assert "primary-secret-key" not in str(err.value)
    assert "secondary-secret-key" not in str(err.value)
    assert "subscription-key" not in str(err.value)


def test_key_mode_primary_never_tries_the_secondary_key(monkeypatch):
    monkeypatch.setattr(config, "COMTRADE_KEY_MODE", "primary")
    http = ScriptedHttp((401, b"{}"))
    monkeypatch.setattr(comtrade, "_http_get", http)
    with pytest.raises(comtrade.ComtradeError):
        comtrade.fetch_final_data(
            period="2023", reporter_code="699", cmd_code="291533", flow_code="M"
        )
    assert len(http.calls) == 1
    assert "secondary-secret-key" not in http.calls[0]


def test_rate_limit_does_not_switch_keys_by_default(monkeypatch):
    http = ScriptedHttp((429, b"Too many requests"), (429, b"Too many requests"))
    monkeypatch.setattr(comtrade, "_http_get", http)
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.fetch_final_data(
            period="2023", reporter_code="699", cmd_code="291533", flow_code="M"
        )
    assert err.value.status == 503
    assert err.value.kind == "rate_limited"
    # Retries used the SAME key; the secondary was never attempted.
    assert len(http.calls) == 2  # MAX_RETRIES = 1 => 2 attempts
    assert all("primary-secret-key" in str(h) for h in http.headers)


def test_rate_limit_uses_secondary_only_when_policy_allows(monkeypatch):
    monkeypatch.setattr(config, "COMTRADE_SECONDARY_ON_RATE_LIMIT", True)
    http = ScriptedHttp((429, b"Too many requests"), (200, payload_with([sample_record()])))
    monkeypatch.setattr(comtrade, "_http_get", http)
    payload = comtrade.fetch_final_data(
        period="2023", reporter_code="699", cmd_code="291533", flow_code="M"
    )
    assert payload["count"] == 1
    assert "primary-secret-key" in str(http.headers[0])
    assert "secondary-secret-key" in str(http.headers[1])


def test_timeout_is_reported_as_gateway_timeout(monkeypatch):
    def raise_timeout(url, headers, timeout):
        raise TimeoutError("timed out")

    monkeypatch.setattr(comtrade, "_http_get", raise_timeout)
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.fetch_final_data(
            period="2023", reporter_code="699", cmd_code="291533", flow_code="M"
        )
    assert err.value.status == 504
    assert err.value.kind == "timeout"


def test_upstream_bad_request_and_bad_payload(monkeypatch):
    http = ScriptedHttp((400, b'{"error": "cmdCode invalid"}'))
    monkeypatch.setattr(comtrade, "_http_get", http)
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.fetch_final_data(
            period="2023", reporter_code="699", cmd_code="999999", flow_code="M"
        )
    assert err.value.status == 400

    http2 = ScriptedHttp((200, b"<html>not json</html>"))
    monkeypatch.setattr(comtrade, "_http_get", http2)
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.fetch_final_data(
            period="2023", reporter_code="699", cmd_code="291533", flow_code="M"
        )
    assert err.value.status == 502


def test_missing_configuration_returns_not_configured(monkeypatch):
    monkeypatch.setattr(config, "COMTRADE_PRIMARY_API_KEY", "")
    monkeypatch.setattr(config, "COMTRADE_SECONDARY_API_KEY", "")
    monkeypatch.setattr(config, "UN_COMTRADE_API_KEY", "")
    http = ScriptedHttp()
    monkeypatch.setattr(comtrade, "_http_get", http)
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.fetch_final_data(
            period="2023", reporter_code="699", cmd_code="291533", flow_code="M", allow_preview=False
        )
    assert err.value.status == 503
    assert err.value.kind == "not_configured"
    assert http.calls == []


def test_repeated_fetch_hits_the_in_process_cache(monkeypatch):
    http = ScriptedHttp(
        (200, payload_with([sample_record()])),
        (200, payload_with([sample_record()])),
    )
    monkeypatch.setattr(comtrade, "_http_get", http)
    comtrade.fetch_final_data(period="2023", reporter_code="699", cmd_code="291533", flow_code="M")
    comtrade.fetch_final_data(period="2023", reporter_code="699", cmd_code="291533", flow_code="M")
    assert len(http.calls) == 1
    # bust_cache forces a fresh upstream call.
    comtrade.fetch_final_data(
        period="2023", reporter_code="699", cmd_code="291533", flow_code="M", bust_cache=True
    )
    assert len(http.calls) == 2


# --- store: insertion, dedupe, sync ------------------------------------------


def test_upsert_prevents_duplicates_for_the_same_natural_key(fake_conn, monkeypatch):
    monkeypatch.setattr(comtrade_store.db, "connect", lambda: fake_conn)
    row = comtrade.normalize_record(sample_record())
    assert comtrade_store.upsert_trades([row], conn=fake_conn) == 1
    # Same record synced again (e.g. next period refresh) must update, not add.
    changed = comtrade.normalize_record(sample_record(primaryValue=1_500_000.0))
    assert comtrade_store.upsert_trades([changed], conn=fake_conn) == 1
    assert len(fake_conn.trades) == 1
    stored = next(iter(fake_conn.trades.values()))
    assert stored["trade_value_usd"] == 1_500_000.0
    assert stored["updated_at"] == "updated"


def test_fetch_and_store_persists_rows_and_sync_state(fake_conn, monkeypatch):
    monkeypatch.setattr(comtrade_store.db, "connect", lambda: fake_conn)
    http = ScriptedHttp((200, payload_with([sample_record()])))
    monkeypatch.setattr(comtrade, "_http_get", http)
    summary = comtrade_store.fetch_and_store(
        hs_code="291533",
        reporter_code="699",
        partner_code="156",
        flow_code="M",
        freq_code="A",
        periods=["2022", "2023"],
        user_id="admin",
    )
    assert summary["fetched"] == 1 and summary["written"] == 1
    assert len(fake_conn.trades) == 1
    state = fake_conn.sync["HS:699:156:M:A"]
    assert state["last_period"] == "2023"
    assert state["last_synced_by"] == "admin"
    assert state["record_count"] == 1
    assert "primary-secret-key" not in json.dumps(state, default=str)


def test_sync_records_upstream_error_without_credentials(fake_conn, monkeypatch):
    monkeypatch.setattr(comtrade_store.db, "connect", lambda: fake_conn)
    http = ScriptedHttp((401, b"{}"), (401, b"{}"))
    monkeypatch.setattr(comtrade, "_http_get", http)
    with pytest.raises(comtrade.ComtradeError):
        comtrade_store.fetch_and_store(
            hs_code="291533", reporter_code="699", partner_code="156",
            flow_code="M", freq_code="A", periods=["2023"],
        )
    comtrade_store.record_sync_error(
        reporter_code="699", partner_code="156", flow_code="M",
        freq_code="A", classification="HS", message="auth failed",
    )
    stored = fake_conn.sync["HS:699:156:M:A"]
    assert stored["last_error"] == "auth failed"


# --- router contract -----------------------------------------------------------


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
        inner = getattr(route, "original_router", None) or getattr(route, "routes", None)
        pending = list(getattr(inner, "routes", inner if isinstance(inner, list) else []) or []) + pending
    raise AssertionError(f"No route matched {method} {path}")


REQUEST = object()


def test_routes_are_registered_under_the_expected_paths():
    assert route_for("GET", "/api/market-radar/price-vs-china").endpoint is market_radar.list_price_vs_china
    assert route_for("GET", "/api/market-radar/price-vs-china/trend").endpoint is market_radar.price_vs_china_trend
    assert route_for("GET", "/api/market-radar/price-vs-china/status").endpoint is market_radar.price_vs_china_status
    assert route_for("POST", "/api/market-radar/price-vs-china/sync").endpoint is market_radar.sync_price_vs_china
    assert route_for("GET", "/api/market-radar/buyer-price-benchmark").endpoint is buyer_benchmark_router.historical_price_benchmark


def test_list_requires_session_and_passes_filters_to_the_store(monkeypatch):
    from fastapi import HTTPException

    called: dict[str, Any] = {}
    monkeypatch.setattr(market_radar, "comtrade_store", types.SimpleNamespace(
        query_trades=lambda **kw: (called.update(kw) or {"rows": [], "total": 0, "limit": kw["limit"], "offset": kw["offset"], "summary": {}}),
        sync_state=lambda **kw: [],
    ))
    # Unauthenticated request is rejected.
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: (_ for _ in ()).throw(HTTPException(401, "Sign in required")))
    with pytest.raises(HTTPException) as err:
        market_radar.list_price_vs_china(REQUEST, hs_code="291533")
    assert err.value.status_code == 401

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1", "role": "Sales"})
    response = market_radar.list_price_vs_china(
        REQUEST, hs_code="291533", reporter_code="699", partner_code="156",
        flow_code="M", freq_code="M", period_from="2020", period_to="2024", limit=25, offset=50,
    )
    assert called["hs_code"] == "291533"
    assert called["reporter_code"] == "699" and called["partner_code"] == "156"
    assert called["flow_code"] == "M"
    assert called["freq_code"] == "M"  # annual and monthly rows never mix
    assert called["period_from"] == "2020" and called["period_to"] == "2024"
    assert called["limit"] == 25 and called["offset"] == 50
    # Source and data-accuracy note are part of the contract.
    assert response["source"] == "UN Comtrade"
    assert "unit value" in response["unit_value_note"].lower()
    assert "not a live market price" in response["unit_value_note"].lower()


def test_sync_requires_admin_role(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1", "role": "Sales"})
    with pytest.raises(HTTPException) as err:
        market_radar.sync_price_vs_china(REQUEST, market_radar.SyncRequest(hs_code="291533"))
    assert err.value.status_code == 403
    assert err.value.detail == "Admin role required"


def test_sync_admin_check_runs_as_route_dependency(monkeypatch):
    """The 403 must fire before body validation, so it is a route dependency."""
    from fastapi import HTTPException

    route = next(
        r for r in market_radar.router.routes
        if getattr(r, "path", "").endswith("/price-vs-china/sync") and "POST" in getattr(r, "methods", set())
    )
    assert route.dependencies, "sync route must declare the Admin dependency"
    admin_dep = next(d.call for d in route.dependant.dependencies if getattr(d.call, "__name__", "") == "_require_admin")
    assert admin_dep is market_radar._require_admin

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1", "role": "Sales"})
    with pytest.raises(HTTPException) as err:
        admin_dep(REQUEST)
    assert err.value.status_code == 403

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "a", "role": "Admin"})
    assert admin_dep(REQUEST) == {"id": "a", "role": "Admin"}


def test_sync_rejects_non_admin_before_body_validation(monkeypatch):
    """A Sales caller gets 403 even when the body would also be a 422."""
    from fastapi.testclient import TestClient

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1", "role": "Sales"})
    client = TestClient(main.app)
    empty_body = client.post("/api/market-radar/price-vs-china/sync", json={})
    assert empty_body.status_code == 403
    assert empty_body.json()["detail"] == "Admin role required"
    bad_body = client.post("/api/market-radar/price-vs-china/sync", json={"hs_code": "not-a-code"})
    assert bad_body.status_code == 403


# --- live buyer / supplier benchmark ---------------------------------------


def test_benchmark_valid_hs6_uses_actual_import_fields_and_parameters(monkeypatch):
    calls: list[dict[str, Any]] = []

    def fetch(**kwargs):
        calls.append(kwargs)
        return {"count": 1, "data": [sample_record(freqCode="M", period="202401")]}

    monkeypatch.setattr(buyer_benchmark.comtrade, "fetch_final_data", fetch)
    result = buyer_benchmark.fetch_benchmark(
        hs_code="291533", reporter_code="699", partner_code="156", side="buyer",
        frequency="monthly", date_from="2024-01", date_to="2024-01",
    )
    assert calls[0]["cmd_code"] == "291533"
    assert calls[0]["flow_code"] == "M"
    assert calls[0]["partner2_code"] == "0" and calls[0]["mot_code"] == "0"
    assert result["rows"][0]["trade_value_usd"] == 1_250_000
    assert result["rows"][0]["quantity"] == 1_000_000
    assert result["rows"][0]["quantity_unit"] == "kg"
    assert result["rows"][0]["unit_value_usd"] == 1.25
    assert result["summary"]["unit_value_usd"] == 1.25
    assert result["currency"] == "USD"


def test_benchmark_hsn8_is_preserved_and_explicitly_mapped_to_hs6(monkeypatch):
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(buyer_benchmark.comtrade, "fetch_final_data", lambda **kw: calls.append(kw) or {"count": 0, "data": []})
    result = buyer_benchmark.fetch_benchmark(
        hs_code="2915.33.00", reporter_code="699", partner_code="156", side="buyer",
        frequency="yearly", date_from="2022-01", date_to="2024-12",
    )
    assert result["entered_hs_code"] == "2915.33.00"
    assert result["normalized_hs_code"] == "29153300"
    assert result["query_hs_code"] == "291533"
    assert result["hs6_fallback"] is True
    assert "do not establish an exact 8-digit" in result["mapping_notice"]
    assert calls[0]["period"] == "2022,2023,2024"
    assert calls[0]["freq_code"] == "A"


@pytest.mark.parametrize(
    ("overrides", "expected_reason"),
    [
        ({"qty": None}, "Unit value unavailable"),
        ({"qty": 0}, "Unit value unavailable"),
        ({"primaryValue": None}, "Unit value unavailable"),
        ({"qtyUnitAbbr": None, "qtyUnitCode": -1}, "Unit value unavailable"),
    ],
)
def test_benchmark_unit_value_requires_value_positive_quantity_and_unit(monkeypatch, overrides, expected_reason):
    monkeypatch.setattr(
        buyer_benchmark.comtrade,
        "fetch_final_data",
        lambda **kw: {"count": 1, "data": [sample_record(freqCode="M", period="202402", **overrides)]},
    )
    result = buyer_benchmark.fetch_benchmark(
        hs_code="291533", reporter_code="699", partner_code="156", side="buyer",
        frequency="monthly", date_from="2024-02", date_to="2024-02",
    )
    assert result["rows"][0]["unit_value_usd"] is None
    assert result["rows"][0]["unit_value_unavailable_reason"] == expected_reason
    assert result["summary"]["unit_value_usd"] is None


def test_benchmark_quarterly_aggregates_monthly_value_and_quantity(monkeypatch):
    records = [
        sample_record(freqCode="M", period="202401", qty=10, primaryValue=100),
        sample_record(freqCode="M", period="202402", qty=30, primaryValue=600),
    ]
    monkeypatch.setattr(buyer_benchmark.comtrade, "fetch_final_data", lambda **kw: {"count": 2, "data": records})
    result = buyer_benchmark.fetch_benchmark(
        hs_code="291533", reporter_code="699", partner_code="156", side="buyer",
        frequency="quarterly", date_from="2024-01", date_to="2024-03",
    )
    assert result["rows"][0]["period"] == "2024-Q1"
    assert result["rows"][0]["trade_value_usd"] == 700
    assert result["rows"][0]["quantity"] == 40
    assert result["rows"][0]["unit_value_usd"] == 17.5


def test_benchmark_does_not_divide_incompatible_quantity_units(monkeypatch):
    records = [
        sample_record(freqCode="M", period="202401", qty=10, qtyUnitAbbr="kg", primaryValue=100),
        sample_record(freqCode="M", period="202402", qty=30, qtyUnitAbbr="pieces", primaryValue=600),
    ]
    monkeypatch.setattr(buyer_benchmark.comtrade, "fetch_final_data", lambda **kw: {"count": 2, "data": records})
    result = buyer_benchmark.fetch_benchmark(
        hs_code="291533", reporter_code="699", partner_code="156", side="buyer",
        frequency="quarterly", date_from="2024-01", date_to="2024-03",
    )
    assert result["rows"][0]["quantity"] is None
    assert result["rows"][0]["unit_value_usd"] is None
    assert result["summary"]["unit_value_usd"] is None


def test_benchmark_cache_key_includes_frequency_and_request_slice(monkeypatch):
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(buyer_benchmark.comtrade, "fetch_final_data", lambda **kw: calls.append(kw) or {"count": 0, "data": []})
    args = dict(hs_code="291533", reporter_code="699", partner_code="156", side="buyer", date_from="2024-01", date_to="2024-03")
    buyer_benchmark.fetch_benchmark(frequency="monthly", **args)
    buyer_benchmark.fetch_benchmark(frequency="monthly", **args)
    buyer_benchmark.fetch_benchmark(frequency="quarterly", **args)
    assert len(calls) == 2


def test_benchmark_empty_response_has_no_fabricated_values(monkeypatch):
    monkeypatch.setattr(buyer_benchmark.comtrade, "fetch_final_data", lambda **kw: {"count": 0, "data": []})
    result = buyer_benchmark.fetch_benchmark(
        hs_code="291533", reporter_code="699", partner_code="156", side="buyer",
        frequency="yearly", date_from="2023-01", date_to="2023-12",
    )
    assert result["rows"] == []
    assert result["summary"] == {"trade_value_usd": None, "quantity": None, "quantity_unit": None, "unit_value_usd": None}


def test_benchmark_rejects_invalid_hs_and_country_codes_before_call(monkeypatch):
    called = []
    monkeypatch.setattr(buyer_benchmark.comtrade, "fetch_final_data", lambda **kw: called.append(kw) or {"data": [], "count": 0})
    base = dict(reporter_code="699", partner_code="156", side="buyer", frequency="yearly", date_from="2023-01", date_to="2023-12")
    with pytest.raises(comtrade.ComtradeError):
        buyer_benchmark.fetch_benchmark(hs_code="2915330", **base)
    with pytest.raises(comtrade.ComtradeError):
        buyer_benchmark.fetch_benchmark(hs_code="291533", **{**base, "reporter_code": "India"})
    assert called == []


def test_benchmark_supplier_side_uses_exports_and_does_not_mask_transient_errors(monkeypatch):
    calls = []

    def rate_limited(**kwargs):
        calls.append(kwargs)
        raise comtrade.ComtradeError(503, "UN Comtrade rate limit reached; try again later", "rate_limited")

    monkeypatch.setattr(buyer_benchmark.comtrade, "fetch_final_data", rate_limited)
    with pytest.raises(comtrade.ComtradeError) as error:
        buyer_benchmark.fetch_benchmark(
            hs_code="291533", reporter_code="156", partner_code="699", side="supplier",
            frequency="yearly", date_from="2023-01", date_to="2023-12",
        )
    assert error.value.kind == "rate_limited"
    assert calls[0]["flow_code"] == "X"


def test_benchmark_supplier_side_calculates_export_unit_value(monkeypatch):
    calls: list[dict[str, Any]] = []
    record = sample_record(freqCode="A", period="2023", flowCode="X", flowDesc="Export", primaryValue=500, qty=25, qtyUnitAbbr="pieces")
    monkeypatch.setattr(buyer_benchmark.comtrade, "fetch_final_data", lambda **kw: calls.append(kw) or {"count": 1, "data": [record]})
    result = buyer_benchmark.fetch_benchmark(
        hs_code="291533", reporter_code="156", partner_code="699", side="supplier",
        frequency="yearly", date_from="2023-01", date_to="2023-12",
    )
    assert calls[0]["flow_code"] == "X"
    assert result["rows"][0]["unit_value_usd"] == 20
    assert result["rows"][0]["quantity_unit"] == "pieces"


def test_sync_auth_failure_returns_502_without_leaking_keys(monkeypatch):
    from fastapi import HTTPException
    import pydantic

    with pytest.raises(pydantic.ValidationError):
        market_radar.SyncRequest(hs_code="abc")  # schema-level rejection
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "a", "role": "Admin"})
    fake_conn = FakeTradeConnection()
    monkeypatch.setattr(comtrade_store.db, "connect", lambda: fake_conn)
    http = ScriptedHttp((401, b"{}"), (401, b"{}"))
    monkeypatch.setattr(comtrade, "_http_get", http)
    with pytest.raises(HTTPException) as err:
        market_radar.sync_price_vs_china(
            REQUEST, market_radar.SyncRequest(hs_code="291533", flow_code="M")
        )
    assert err.value.status_code == 502
    assert "primary-secret-key" not in err.value.detail
    assert "secondary-secret-key" not in err.value.detail
    # The failed sync is recorded for the UI, again without credentials.
    recorded = json.dumps(fake_conn.sync, default=str)
    assert "primary-secret-key" not in recorded
    assert "secondary-secret-key" not in recorded


def test_sync_response_and_logs_never_contain_the_api_keys(monkeypatch):
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "a", "role": "Admin"})
    captured: dict[str, Any] = {}
    monkeypatch.setattr(market_radar, "comtrade_store", types.SimpleNamespace(
        fetch_and_store=lambda **kw: (captured.update(kw) or {"fetched": 2, "written": 2, "periods": ["2023"], "upstream_count": 2}),
        record_sync_error=lambda **kw: None,
    ))
    response = market_radar.sync_price_vs_china(
        REQUEST, market_radar.SyncRequest(hs_code="291533", reporter_code="699", partner_code="156", flow_code="M")
    )
    assert response["written"] == 2
    # Default window: last 5 annual periods ending with the current year, capped.
    import datetime as _dt
    year = _dt.datetime.now(_dt.timezone.utc).year
    assert captured["periods"] == [str(y) for y in range(year - 4, year + 1)]
    body = json.dumps(response, default=str)
    assert "primary-secret-key" not in body
    assert "secondary-secret-key" not in body


def test_trend_validates_hs_code(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "a", "role": "Sales"})
    monkeypatch.setattr(market_radar, "comtrade_store", types.SimpleNamespace(query_trend=lambda **kw: []))
    with pytest.raises(HTTPException) as err:
        market_radar.price_vs_china_trend(REQUEST, hs_code="zz")
    assert err.value.status_code == 400


def test_trend_accepts_dotted_hs_code(monkeypatch):
    called: dict[str, Any] = {}
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "a", "role": "Sales"})
    monkeypatch.setattr(market_radar, "comtrade_store", types.SimpleNamespace(query_trend=lambda **kw: (called.update(kw) or [])))
    response = market_radar.price_vs_china_trend(REQUEST, hs_code="2914.29")
    assert response["hs_code"] == "2914.29"
    assert called["hs_code"] == "291429"


def test_status_reports_configuration_without_keys(monkeypatch):
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "a", "role": "Admin"})
    monkeypatch.setattr(market_radar, "comtrade_store", types.SimpleNamespace(sync_state=lambda **kw: []))
    response = market_radar.price_vs_china_status(REQUEST)
    assert response["configured"] is True
    assert response["provider"] == "UN Comtrade"
    assert "primary-secret-key" not in json.dumps(response)


# --- Excel column mapping ----------------------------------------------------

from core import comtrade_mapping  # noqa: E402


def test_excel_mapping_column_order_matches_the_worksheet():
    assert comtrade_mapping.EXCEL_COLUMNS == [
        "DATA SOURCE",
        "DATE",
        "HS CODE",
        "SITC",
        "PRODUCT DESCRIPTION",
        "SUPPLIER",
        "PURCHASER",
        "COUNTRY OF ORIGIN",
        "PURCHASING COUNTRY",
        "TOTAL VALUE",
        "UNIT PRICE",
        "WEIGHT (KG)",
    ]


def test_excel_mapping_import_origin_is_the_partner_country():
    """Imports/Re-imports: goods come FROM the partner, the reporter buys."""
    row = comtrade.normalize_record(sample_record())
    for flow in ("M", "I"):
        mapped = comtrade_mapping.map_trade_row_to_excel({**row, "flow_code": flow})
        assert mapped["COUNTRY OF ORIGIN"] == "China"
        assert mapped["PURCHASING COUNTRY"] == "India"
        assert mapped["flow_code"] == flow


def test_excel_mapping_export_origin_is_the_reporter_country():
    """Exports/Re-exports: the reporter ships TO the partner (the destination)."""
    row = comtrade.normalize_record(sample_record())
    for flow in ("X", "R"):
        mapped = comtrade_mapping.map_trade_row_to_excel({**row, "flow_code": flow})
        assert mapped["COUNTRY OF ORIGIN"] == "India"
        assert mapped["PURCHASING COUNTRY"] == "China"
    # A World partner is kept as reported, never turned into a company/country.
    world = comtrade_mapping.map_trade_row_to_excel({**row, "flow_code": "M", "partner_name": "World", "partner_code": "0"})
    assert world["COUNTRY OF ORIGIN"] == "World"
    assert world["PURCHASING COUNTRY"] == "India"


def test_excel_mapping_company_columns_stay_empty():
    """UN Comtrade names no companies — nothing may be invented."""
    row = comtrade.normalize_record(sample_record())
    for flow in ("M", "X"):
        mapped = comtrade_mapping.map_trade_row_to_excel({**row, "flow_code": flow})
        assert mapped["SUPPLIER"] is None
        assert mapped["PURCHASER"] is None


def test_excel_mapping_unit_value_formula_and_missing_values():
    """UNIT PRICE = value / weight x 1000, only with a valid pair."""
    row = comtrade.normalize_record(
        sample_record(primaryValue=1_250_000.0, netWgt=1_000_000.0, qty=1_000_000.0)
    )
    mapped = comtrade_mapping.map_trade_row_to_excel(row)
    assert mapped["TOTAL VALUE"] == pytest.approx(1_250_000.0)
    assert mapped["WEIGHT (KG)"] == pytest.approx(1_000_000.0)
    assert mapped["UNIT PRICE"] == pytest.approx(1250.0)

    # Net weight missing / zero / negative -> no unit price, original fields kept.
    for bad_weight in (None, 0, -5):
        m = comtrade_mapping.map_trade_row_to_excel({**row, "net_wgt_kg": bad_weight})
        assert m["UNIT PRICE"] is None
        assert m["TOTAL VALUE"] == pytest.approx(1_250_000.0)
    # Trade value missing / zero -> no unit price either.
    for bad_value in (None, 0, -1):
        m = comtrade_mapping.map_trade_row_to_excel({**row, "trade_value_usd": bad_value})
        assert m["UNIT PRICE"] is None
    # Both missing -> the column itself is empty, not a fabricated 0.
    m = comtrade_mapping.map_trade_row_to_excel({**row, "net_wgt_kg": None, "trade_value_usd": None})
    assert m["TOTAL VALUE"] is None and m["WEIGHT (KG)"] is None


def test_excel_mapping_columns_carry_only_values_present_in_the_record():
    """Missing and placeholder text must never show up as invented content."""
    row = comtrade.normalize_record(
        sample_record(cmdDesc=None, netWgt=None, primaryValue=None, qty=None)
    )
    mapped = comtrade_mapping.map_trade_row_to_excel(row)
    assert mapped["DATA SOURCE"] == "UN Comtrade"
    assert mapped["DATE"] == "2023"          # reporting period
    assert mapped["HS CODE"] == "291533"     # selected/returned commodity code
    assert mapped["PRODUCT DESCRIPTION"] is None  # not reported -> empty, not fabricated
    assert mapped["UNIT PRICE"] is None
    # Placeholder strings are treated as missing.
    assert comtrade_mapping._text("N/A") is None
    assert comtrade_mapping._text("  ") is None
    assert comtrade_mapping._text("-") is None


def test_excel_mapping_sitc_only_when_the_classification_is_sitc():
    row = comtrade.normalize_record(sample_record())
    assert comtrade_mapping.map_trade_row_to_excel(row)["SITC"] is None  # HS request
    sitc_row = comtrade_mapping.map_trade_row_to_excel({**row, "classification_code": "SITC"})
    assert sitc_row["SITC"] == "291533"  # the returned code IS a SITC code
    # No HS->SITC crosswalk in this project: never guess one.
    assert comtrade_mapping.map_trade_row_to_excel({**row, "classification_code": "HS6"})["SITC"] is None


def test_unit_price_note_labels_the_number_as_an_average_trade_unit_value():
    note = comtrade_mapping.UNIT_PRICE_NOTE.lower()
    assert "average trade unit value" in note
    assert "not a live market price" in note
    assert "supplier quotation" in note


# --- official country reference ---------------------------------------------


def reference_payload() -> bytes:
    return json.dumps(
        {
            "results": [
                {"reporterCode": 699, "reporterDesc": "India", "reporterCodeIsoAlpha2": "IN", "reporterCodeIsoAlpha3": "IND"},
                {"reporterCode": 156, "reporterDesc": "China", "reporterCodeIsoAlpha2": "CN", "reporterCodeIsoAlpha3": "CHN"},
                {"reporterCode": 4, "reporterDesc": "Afghanistan", "isGroup": 0},
            ]
        }
    ).encode()


def test_reference_fetch_uses_the_public_file_and_no_api_key(monkeypatch):
    http = ScriptedHttp((200, reference_payload()))
    monkeypatch.setattr(comtrade, "_http_get", http)
    countries = comtrade.fetch_reference_countries()
    # The public file needs no subscription key, so quota is never spent.
    assert "subscription-key" not in http.calls[0]
    assert "COMTRADE_PRIMARY" not in json.dumps(http.calls)
    assert {c["code"] for c in countries} == {"699", "156", "4"}
    by_code = {c["code"]: c for c in countries}
    assert by_code["699"]["iso3"] == "IND" and by_code["699"]["iso2"] == "IN"
    assert by_code["699"]["name"] == "India"
    # Sorted by name for the dropdown.
    assert [c["name"] for c in countries] == ["Afghanistan", "China", "India"]


def test_reference_fetch_reports_upstream_failures(monkeypatch):
    monkeypatch.setattr(comtrade, "_http_get", ScriptedHttp((503, b"busy")))
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.fetch_reference_countries()
    assert err.value.status == 502

    monkeypatch.setattr(comtrade, "_http_get", ScriptedHttp((200, b"not json")))
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.fetch_reference_countries()
    assert err.value.status == 502


def test_reference_route_returns_reporters_partners_world_and_flows(monkeypatch):
    from fastapi import HTTPException

    official = {
        "countries": [{"code": "699", "name": "India", "iso2": "IN", "iso3": "IND", "is_group": False}],
        "source": "UN Comtrade reporter reference",
        "fetched_at": "2026-01-01T00:00:00+00:00",
    }
    monkeypatch.setattr(market_radar, "comtrade_store", types.SimpleNamespace(
        official_reference_countries=lambda **kw: official,
        reference_countries=lambda **kw: [],
    ))
    # Unauthenticated callers are rejected.
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: (_ for _ in ()).throw(HTTPException(401, "Sign in required")))
    with pytest.raises(HTTPException) as err:
        market_radar.price_vs_china_reference(REQUEST)
    assert err.value.status_code == 401

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1", "role": "Sales"})
    out = market_radar.price_vs_china_reference(REQUEST)
    assert out["reporters"] == official["countries"]
    # Partners share the reporter code space plus World (0), the aggregate.
    assert out["partners"][-1] == {"code": "0", "name": "World"}
    assert {f["code"] for f in out["flows"]} == {"M", "X", "R", "I"}
    assert "HS" in out["classifications"] and "SITC" in out["classifications"]
    assert out["source"] == "UN Comtrade reporter reference"
    assert json.dumps(out) and "primary-secret-key" not in json.dumps(out)


def test_reference_route_falls_back_to_countries_stored_locally(monkeypatch):
    """No official reference at all -> countries already in the database."""
    local = [{"code": "699", "name": "India"}, {"code": "156", "name": "China"}]
    monkeypatch.setattr(market_radar, "comtrade_store", types.SimpleNamespace(
        official_reference_countries=lambda **kw: None,
        reference_countries=lambda **kw: local,
    ))
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1", "role": "Sales"})
    out = market_radar.price_vs_china_reference(REQUEST)
    assert out["reporters"] == local
    assert out["source"] == "Countries present in locally stored trade rows"


def test_export_route_maps_rows_into_the_excel_column_order(monkeypatch):
    from fastapi import HTTPException

    row = comtrade.normalize_record(sample_record())
    called: dict[str, Any] = {}
    monkeypatch.setattr(market_radar, "comtrade_store", types.SimpleNamespace(
        query_trades=lambda **kw: (called.update(kw) or {"rows": [row], "total": 1, "limit": kw["limit"], "offset": 0, "summary": {}}),
    ))
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: (_ for _ in ()).throw(HTTPException(401, "Sign in required")))
    with pytest.raises(HTTPException) as err:
        market_radar.price_vs_china_export(REQUEST, hs_code="291533")
    assert err.value.status_code == 401

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1", "role": "Sales"})
    out = market_radar.price_vs_china_export(
        REQUEST, hs_code="291533", reporter_code="699", partner_code="156",
        flow_code="M", freq_code="A", period_from="2020", period_to="2024", limit=1000,
    )
    # The filters reach the store unchanged.
    assert called["hs_code"] == "291533" and called["reporter_code"] == "699"
    assert called["partner_code"] == "156" and called["flow_code"] == "M"
    assert called["freq_code"] == "A"
    assert called["limit"] == 1000

    assert out["columns"] == comtrade_mapping.EXCEL_COLUMNS
    assert out["total"] == 1 and out["truncated"] is False
    mapped = out["rows"][0]
    # Every worksheet column is present and ordered.
    assert list(mapped)[:12] == comtrade_mapping.EXCEL_COLUMNS
    assert mapped["DATA SOURCE"] == "UN Comtrade"
    assert mapped["DATE"] == "2023"
    assert mapped["HS CODE"] == "291533"
    assert mapped["COUNTRY OF ORIGIN"] == "China"
    assert mapped["PURCHASING COUNTRY"] == "India"
    assert mapped["SUPPLIER"] is None and mapped["PURCHASER"] is None
    assert mapped["UNIT PRICE"] == pytest.approx(1250.0)
    # The response documents the business rules that produced these cells.
    assert "partner" in out["country_rules"]["imports"]
    assert "destination" in out["country_rules"]["exports"]
    assert "names no companies" in out["country_rules"]["companies"]
    assert "average trade unit value" in out["unit_price_note"].lower()
    assert out["source"] == "UN Comtrade"


def test_export_limit_is_capped_and_route_is_registered(monkeypatch):
    from fastapi.testclient import TestClient

    # Registration (read endpoints need no Admin dependency).
    assert route_for("GET", "/api/market-radar/price-vs-china/reference").endpoint is market_radar.price_vs_china_reference
    assert route_for("GET", "/api/market-radar/price-vs-china/export").endpoint is market_radar.price_vs_china_export

    row = comtrade.normalize_record(sample_record())
    called: dict[str, Any] = {}
    monkeypatch.setattr(market_radar, "comtrade_store", types.SimpleNamespace(
        query_trades=lambda **kw: (called.update(kw) or {"rows": [row], "total": 1, "limit": kw["limit"], "offset": 0, "summary": {}}),
    ))
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1", "role": "Sales"})

    client = TestClient(main.app)
    # A limit beyond the cap is rejected by validation, not silently truncated.
    response = client.get("/api/market-radar/price-vs-china/export?hs_code=291533&limit=99999")
    assert response.status_code == 422
    # Omitting the limit uses the export default, resolved by the real solver.
    ok = client.get("/api/market-radar/price-vs-china/export?hs_code=291533")
    assert ok.status_code == 200
    assert called["limit"] == 1000
    assert ok.json()["columns"] == comtrade_mapping.EXCEL_COLUMNS


# --- global price list (many reporters in one pull) ------------------------


def test_validate_reporter_codes_cleans_dedupes_and_caps():
    assert comtrade.validate_reporter_codes(["699", " 156 ", "699"]) == ["699", "156"]
    for bad in (["abc"], ["6999"], [""], []):
        with pytest.raises(comtrade.ComtradeError) as err:
            comtrade.validate_reporter_codes(bad)
        assert err.value.status == 400
    too_many = [str(i % 900 + 1) for i in range(comtrade.MAX_REPORTERS_PER_REQUEST + 1)]
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.validate_reporter_codes(too_many)
    assert err.value.status == 400


def test_validate_query_accepts_a_comma_separated_reporter_list():
    comtrade.validate_query(hs_code="291533", reporter_code="699,156,276", flow_code="M", period="2023")
    with pytest.raises(comtrade.ComtradeError) as err:
        comtrade.validate_query(hs_code="291533", reporter_code="699,abc", flow_code="M", period="2023")
    assert err.value.status == 400


def test_fetch_and_store_global_pulls_many_countries_in_one_call(fake_conn, monkeypatch):
    monkeypatch.setattr(comtrade_store.db, "connect", lambda: fake_conn)
    records = [
        sample_record(datasetCode=None, reporterCode=699, reporterDesc="India"),
        sample_record(datasetCode=None, reporterCode=156, reporterDesc="China"),
        sample_record(datasetCode=None, reporterCode=276, reporterDesc="Germany"),
    ]
    http = ScriptedHttp((200, payload_with(records)))
    monkeypatch.setattr(comtrade, "_http_get", http)
    summary = comtrade_store.fetch_and_store_global(
        hs_code="291533",
        reporter_codes=["699", "156", "276"],
        partner_code="0",
        flow_code="M",
        freq_code="A",
        periods=["2023"],
        user_id="admin",
    )
    # Three countries, ONE upstream request (Comtrade takes a comma-separated
    # reporter list), and the codes travel joined in that request.
    assert len(http.calls) == 1 and summary["requests"] == 1
    assert "reporterCode=699%2C156%2C276" in http.calls[0]
    assert summary["reporters_requested"] == 3 and summary["reporters_synced"] == 3
    assert summary["written"] == 3 and len(fake_conn.trades) == 3
    # Each country gets its own sync-state row with its own record count.
    assert fake_conn.sync["HS:699:0:M:A"]["record_count"] == 1
    assert fake_conn.sync["HS:276:0:M:A"]["last_synced_by"] == "admin"
    # Re-running the same pull updates rows, never duplicates them.
    http2 = ScriptedHttp((200, payload_with(records)))
    monkeypatch.setattr(comtrade, "_http_get", http2)
    comtrade_store.fetch_and_store_global(
        hs_code="291533", reporter_codes=["699", "156", "276"], partner_code="0",
        flow_code="M", freq_code="A", periods=["2023"], user_id="admin",
    )
    assert len(fake_conn.trades) == 3


def test_fetch_and_store_global_chunks_when_the_slice_exceeds_max_records(fake_conn, monkeypatch):
    """records ~= reporters x periods, so the reporter list is split into calls."""
    monkeypatch.setattr(comtrade_store.db, "connect", lambda: fake_conn)
    monkeypatch.setattr(config, "COMTRADE_MAX_RECORDS", 2)  # two records per call
    http = ScriptedHttp(
        (200, payload_with([
            sample_record(datasetCode=None, reporterCode=699, reporterDesc="India"),
            sample_record(datasetCode=None, reporterCode=156, reporterDesc="China"),
        ])),
        (200, payload_with([sample_record(datasetCode=None, reporterCode=276, reporterDesc="Germany")])),
    )
    monkeypatch.setattr(comtrade, "_http_get", http)
    summary = comtrade_store.fetch_and_store_global(
        hs_code="291533", reporter_codes=["699", "156", "276"], partner_code="0",
        flow_code="M", freq_code="A", periods=["2023"],
    )
    assert len(http.calls) == 2 and summary["requests"] == 2
    assert summary["written"] == 3 and summary["reporters_synced"] == 3
    assert len(fake_conn.trades) == 3


def test_sync_route_all_reporters_uses_the_reference_and_skips_groups(monkeypatch):
    """all_reporters pulls the official list; regional groups are excluded."""
    from fastapi import HTTPException

    called: dict[str, Any] = {}

    def fake_global(**kw):
        called.update(kw)
        return {
            "fetched": 2, "written": 2, "periods": kw["periods"], "upstream_count": 2,
            "reporters_requested": len(kw["reporter_codes"]), "reporters_synced": 2, "requests": 1,
        }

    monkeypatch.setattr(market_radar, "comtrade_store", types.SimpleNamespace(
        official_reference_countries=lambda **kw: {"countries": [
            {"code": "699", "name": "India", "is_group": False},
            {"code": "975", "name": "ASEAN", "is_group": True},
        ]},
        fetch_and_store_global=fake_global,
        fetch_and_store=lambda **kw: (_ for _ in ()).throw(AssertionError("single-country path must not run")),
        record_sync_error=lambda **kw: None,
    ))
    # A Sales caller is still rejected before anything runs.
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1", "role": "Sales"})
    with pytest.raises(HTTPException) as err:
        market_radar.sync_price_vs_china(
            REQUEST, market_radar.SyncRequest(hs_code="291533", all_reporters=True, period_from="2023", period_to="2023")
        )
    assert err.value.status_code == 403

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "a", "role": "Admin"})
    out = market_radar.sync_price_vs_china(
        REQUEST,
        market_radar.SyncRequest(
            hs_code="291533", all_reporters=True, partner_code="0",
            flow_code="M", freq_code="A", period_from="2023", period_to="2023",
        ),
    )
    assert called["reporter_codes"] == ["699"]  # the ASEAN group is skipped
    assert called["partner_code"] == "0" and called["periods"] == ["2023"]
    assert out["reporters_synced"] == 2
    assert "primary-secret-key" not in json.dumps(out)


def test_sync_route_rejects_an_invalid_reporter_list(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(market_radar, "comtrade_store", types.SimpleNamespace(
        official_reference_countries=lambda **kw: {"countries": []},
        fetch_and_store_global=lambda **kw: (_ for _ in ()).throw(AssertionError("must not run")),
        fetch_and_store=lambda **kw: (_ for _ in ()).throw(AssertionError("must not run")),
        record_sync_error=lambda **kw: None,
    ))
    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "a", "role": "Admin"})
    with pytest.raises(HTTPException) as err:
        market_radar.sync_price_vs_china(
            REQUEST, market_radar.SyncRequest(hs_code="291533", reporter_codes=["abc"])
        )
    assert err.value.status_code == 400


# --- real-Postgres coverage ------------------------------------------------
# The by_origin aggregate is SQL (GROUP BY partner), which the in-memory
# double above cannot express, so it is asserted against a scratch database.
# Run with:  TEST_DATABASE_URL=postgres://user:pass@host/app_test pytest ...


@pytest.mark.skipif(
    not (TEST_DATABASE_URL and REAL_PSYCOPG),
    reason="needs a real psycopg and TEST_DATABASE_URL (offline run)",
)
def test_query_trades_groups_by_origin_over_the_whole_slice():
    import psycopg
    from psycopg.rows import dict_row

    conn = psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row)
    try:
        for statement in core_db.SCHEMA_SQL:
            conn.execute(statement)
        # Scratch database only — never the application data.
        conn.execute("DELETE FROM comtrade_trades WHERE cmd_code = '291533'")
        conn.commit()

        def rec(**overrides):
            return comtrade.normalize_record(sample_record(datasetCode=None, **overrides))

        written = comtrade_store.upsert_trades(
            [
                rec(period="2023", partnerCode=156, partnerDesc="China",
                    primaryValue=1_250_000.0, netWgt=1_000_000.0, qty=1_000_000.0),
                rec(period="2022", partnerCode=156, partnerDesc="China",
                    primaryValue=1_000_000.0, netWgt=1_000_000.0, qty=1_000_000.0),
                rec(period="2023", partnerCode=276, partnerDesc="Germany",
                    primaryValue=750_000.0, netWgt=500_000.0, qty=500_000.0),
            ],
            conn=conn,
        )
        assert written == 3

        out = comtrade_store.query_trades(hs_code="291533", freq_code="A", conn=conn)
        by = {o["partner_code"]: o for o in out["by_origin"]}
        assert set(by) == {"156", "276"}

        cn = by["156"]
        assert cn["records"] == 2 and cn["periods"] == 2
        assert cn["trade_value_usd"] == pytest.approx(2_250_000.0)
        assert cn["net_wgt_kg"] == pytest.approx(2_000_000.0)
        # value / net weight * 1000, the same unit-value rule as the summary
        assert cn["unit_value_usd_per_t"] == pytest.approx(1125.0)
        assert cn["min_unit_value"] == pytest.approx(1000.0)
        assert cn["max_unit_value"] == pytest.approx(1250.0)
        assert by["276"]["unit_value_usd_per_t"] == pytest.approx(1500.0)

        # sorted by volume desc, the order the legacy "Origins compared" table uses
        assert [o["partner_code"] for o in out["by_origin"]] == ["156", "276"]

        # aggregates cover the WHOLE slice even when the page holds fewer rows
        page = comtrade_store.query_trades(hs_code="291533", freq_code="A", limit=1, conn=conn)
        assert len(page["rows"]) == 1
        assert len(page["by_origin"]) == 2

        # and filters still scope the aggregate
        only_de = comtrade_store.query_trades(hs_code="291533", partner_code="276", conn=conn)
        assert [o["partner_code"] for o in only_de["by_origin"]] == ["276"]
    finally:
        conn.close()


@pytest.mark.skipif(
    not (TEST_DATABASE_URL and REAL_PSYCOPG),
    reason="needs a real psycopg and TEST_DATABASE_URL (offline run)",
)
def test_query_trades_reports_a_per_country_price_list():
    """by_reporter groups the slice by reporting country for the global table."""
    import psycopg
    from psycopg.rows import dict_row

    conn = psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row)
    try:
        for statement in core_db.SCHEMA_SQL:
            conn.execute(statement)
        # Scratch database only — scoped to this test's slice.
        conn.execute("DELETE FROM comtrade_trades WHERE cmd_code = '291533'")
        conn.commit()

        def rec(**overrides):
            return comtrade.normalize_record(sample_record(datasetCode=None, **overrides))

        comtrade_store.upsert_trades(
            [
                rec(reporterCode=699, reporterDesc="India", period="2023", partnerCode=0,
                    primaryValue=7_053_658.147, netWgt=6_931_955.0, qty=6_931_955.0),
                rec(reporterCode=752, reporterDesc="Sweden", period="2023", partnerCode=0,
                    primaryValue=709_970.0, netWgt=1_000_000.0, qty=1_000_000.0),
                rec(reporterCode=528, reporterDesc="Netherlands", period="2023", partnerCode=0,
                    primaryValue=1_000_000.0, netWgt=1_000_000.0, qty=1_000_000.0),
                # A country with no weight must stay listed but price-less.
                rec(reporterCode=276, reporterDesc="Germany", period="2023", partnerCode=0,
                    primaryValue=500_000.0, netWgt=None, qty=None),
            ],
            conn=conn,
        )

        out = comtrade_store.query_trades(hs_code="291533", freq_code="A", conn=conn)
        by = {r["reporter_code"]: r for r in out["by_reporter"]}
        assert set(by) == {"699", "752", "528", "276"}
        assert by["699"]["unit_value_usd_per_t"] == pytest.approx(1017.56)
        assert by["752"]["unit_value_usd_per_t"] == pytest.approx(709.97)
        assert by["276"]["unit_value_usd_per_t"] is None  # weight missing
        assert by["276"]["trade_value_usd"] == pytest.approx(500_000.0)  # value preserved

        # volume order (the SQL default), whole slice even on a small page
        assert [r["reporter_code"] for r in out["by_reporter"]][:1] == ["699"]
        page = comtrade_store.query_trades(hs_code="291533", freq_code="A", limit=1, conn=conn)
        assert len(page["by_reporter"]) == 4

        # the partner aggregate stays in the response alongside it
        assert {o["partner_code"] for o in out["by_origin"]} == {"0"}
    finally:
        conn.close()


@pytest.mark.skipif(
    not (TEST_DATABASE_URL and REAL_PSYCOPG),
    reason="needs a real psycopg and TEST_DATABASE_URL (offline run)",
)
def test_country_price_list_spans_all_reporters_when_records_are_filtered():
    """The reporter filter scopes records/KPIs/origins — never by_reporter."""
    import psycopg
    from psycopg.rows import dict_row

    conn = psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row)
    try:
        for statement in core_db.SCHEMA_SQL:
            conn.execute(statement)
        # Scratch database only — scoped to this test's slice.
        conn.execute("DELETE FROM comtrade_trades WHERE cmd_code = '291533'")
        conn.commit()

        def rec(**overrides):
            return comtrade.normalize_record(sample_record(datasetCode=None, **overrides))

        comtrade_store.upsert_trades(
            [
                rec(reporterCode=699, reporterDesc="India", period="2023", partnerCode=156,
                    primaryValue=1_000_000.0, netWgt=1_000_000.0, qty=1_000_000.0),
                rec(reporterCode=752, reporterDesc="Sweden", period="2023", partnerCode=156,
                    primaryValue=500_000.0, netWgt=1_000_000.0, qty=1_000_000.0),
            ],
            conn=conn,
        )

        out = comtrade_store.query_trades(hs_code="291533", reporter_code="699", conn=conn)
        # Records, summary and the origins table follow the reporter filter …
        assert {r["reporter_code"] for r in out["rows"]} == {"699"}
        assert out["summary"]["rows"] == 1
        assert {o["partner_code"] for o in out["by_origin"]} == {"156"}
        # … while the country price list still compares every country.
        by = {r["reporter_code"]: r for r in out["by_reporter"]}
        assert set(by) == {"699", "752"}
        assert by["752"]["unit_value_usd_per_t"] == pytest.approx(500.0)
        assert by["699"]["unit_value_usd_per_t"] == pytest.approx(1000.0)
    finally:
        conn.close()


@pytest.mark.skipif(
    not (TEST_DATABASE_URL and REAL_PSYCOPG),
    reason="needs a real psycopg and TEST_DATABASE_URL (offline run)",
)
def test_official_reference_countries_is_cached_and_survives_a_bad_upstream(monkeypatch):
    """The country selector keeps working offline after one successful refresh."""
    import psycopg
    from psycopg.rows import dict_row

    conn = psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row)
    try:
        for statement in core_db.SCHEMA_SQL:
            conn.execute(statement)
        # Scratch database only — scoped to the codes this test writes.
        conn.execute("DELETE FROM comtrade_reference_countries WHERE code IN ('699', '156', '4')")
        conn.commit()

        def fetch_ok():
            return [
                {"code": "699", "name": "India", "iso2": "IN", "iso3": "IND", "is_group": 0},
                {"code": "156", "name": "China", "iso2": "CN", "iso3": "CHN", "is_group": 0},
            ]

        def fetch_down():
            raise comtrade.ComtradeError(502, "reference file unreachable", "upstream")

        # 1. Empty cache + unreachable upstream -> no official reference.
        monkeypatch.setattr(comtrade, "fetch_reference_countries", fetch_down)
        assert comtrade_store.official_reference_countries(conn=conn) is None

        # 2. One successful refresh caches the official list.
        monkeypatch.setattr(comtrade, "fetch_reference_countries", fetch_ok)
        fresh = comtrade_store.official_reference_countries(force=True, conn=conn)
        assert fresh is not None
        assert {c["code"] for c in fresh["countries"]} == {"699", "156"}
        assert fresh["source"] == "UN Comtrade reporter reference"
        assert fresh["fetched_at"]

        # 3. A fresh cache is served without touching upstream at all.
        calls: list[int] = []
        monkeypatch.setattr(comtrade, "fetch_reference_countries", lambda: calls.append(1) or fetch_ok())
        again = comtrade_store.official_reference_countries(conn=conn)
        assert again is not None and calls == []

        # 4. Upstream down later -> the cached list is still served.
        monkeypatch.setattr(comtrade, "fetch_reference_countries", fetch_down)
        stale = comtrade_store.official_reference_countries(force=True, conn=conn)
        assert stale is not None
        assert {c["code"] for c in stale["countries"]} == {"699", "156"}
        assert "cached" in stale["source"]

        # 5. Re-syncing the reference updates rows instead of duplicating them.
        def fetch_revised():
            first, second = fetch_ok()
            return [{**first, "name": "India (revised)"}, second]

        monkeypatch.setattr(comtrade, "fetch_reference_countries", fetch_revised)
        refreshed = comtrade_store.official_reference_countries(force=True, conn=conn)
        assert refreshed is not None
        assert len(refreshed["countries"]) == 2
        assert {c["name"] for c in refreshed["countries"]} == {"India (revised)", "China"}
    finally:
        conn.close()


def test_8_digit_hsn_filters_match_6_digit_subheading():
    clause, params = comtrade_store._build_filters(
        hs_code="29153300",
        reporter_code="699",
        partner_code=None,
        flow_code=None,
        period_from=None,
        period_to=None,
        search=None,
    )
    assert "cmd_code = %s OR cmd_code LIKE %s OR cmd_code = %s" in clause
    assert "29153300" in params
    assert "291533" in params


def test_8_digit_hsn_sync_falls_back_to_6_digit(fake_conn, monkeypatch):
    """If Comtrade rejects an 8-digit code with 400, it falls back to 6 digits."""
    monkeypatch.setattr(comtrade_store.db, "connect", lambda: fake_conn)
    http = ScriptedHttp(
        (400, b'{"error": "cmdCode invalid"}'),
        (200, payload_with([sample_record(cmdCode="291533")])),
    )
    monkeypatch.setattr(comtrade, "_http_get", http)

    summary = comtrade_store.fetch_and_store(
        hs_code="29153300",
        reporter_code="699",
        partner_code="156",
        flow_code="M",
        freq_code="A",
        periods=["2023"],
    )
    assert summary["fetched"] == 1
    assert len(fake_conn.trades) == 1
    stored = next(iter(fake_conn.trades.values()))
    assert stored["cmd_code"] == "291533"

