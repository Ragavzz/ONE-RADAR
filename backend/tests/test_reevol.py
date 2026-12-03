"""Supplier directory tests (Finder → supplier lookup).

Covers query routing (HS code vs company name vs invalid), upstream field
normalisation, empty and malformed payloads, error mapping, caching, the
session guard and the guarantee that the directory key never reaches a
response.

No network required: the upstream transport is replaced by a scripted double,
the same seam the Comtrade tests use.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
from starlette.routing import Match
from starlette.types import Scope

# Keep the backend importable without the PostgreSQL driver (mirrors
# test_comtrade.py).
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
from core import reevol  # noqa: E402
from core import security as core_security  # noqa: E402
from routers import suppliers  # noqa: E402
import config  # noqa: E402

SECRET_KEY = "rsk_pub_test_key_do_not_leak"


# --- doubles ---------------------------------------------------------------


class ScriptedHttp:
    """Upstream double: pops (status, body) responses and logs each call."""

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


class TimeoutHttp:
    """Upstream double that never answers, like a hung directory."""

    def __init__(self):
        self.calls: list[str] = []

    def __call__(self, url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
        self.calls.append(url)
        raise OSError("connection timed out")


def card(**overrides: Any) -> dict[str, Any]:
    base = {
        "id": "cmn1",
        "slug": "acme-chemicals",
        "legalNameEn": "Acme Chemicals Ltd",
        "legalNameZh": None,
        "hqCity": "Shanghai",
        "hqCountry": "China",
        "industryPrimary": "Chemicals",
        "hsCodes": ["3901", "3902"],
        "visibilityScore": 0.42,
        "url": "https://source.reevol.com/en/suppliers/acme-chemicals/",
        # Not in CARD_FIELDS: must be dropped by normalisation.
        "internalScore": 99,
    }
    base.update(overrides)
    return base


def supplier_list(cards: list[dict[str, Any]]) -> bytes:
    return json.dumps({"results": cards}).encode()


def raw(body: Any) -> bytes:
    return json.dumps(body).encode()


REQUEST = object()


def route_for(method: str, path: str):
    scope: Scope = {
        "type": "http", "http_version": "1.1", "method": method,
        "path": path, "raw_path": path.encode(), "root_path": "", "scheme": "http",
        "query_string": b"", "headers": [], "client": ("test", 1), "server": ("test", 80),
    }

    # Handles both FastAPI nesting shapes: a direct APIRoute, a router with
    # .routes, and the newer _IncludedRouter that keeps its APIRouter on
    # .original_router (verified against 0.115 and 0.162).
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


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    """Isolate config, cache and throttle between tests."""
    monkeypatch.setattr(config, "REEVOL_API_KEY", SECRET_KEY)
    monkeypatch.setattr(config, "REEVOL_BASE_URL", "https://directory.test/api/v1")
    monkeypatch.setattr(config, "REEVOL_TIMEOUT_SECONDS", 5)
    monkeypatch.setattr(config, "REEVOL_MIN_REQUEST_INTERVAL", 0.0)
    monkeypatch.setattr(config, "REEVOL_CACHE_TTL_SECONDS", 1800)
    reevol._response_cache.clear()
    yield


# --- routing: what a search box entry becomes --------------------------------


def test_hs_code_routes_to_the_by_hs_code_endpoint(monkeypatch):
    http = ScriptedHttp((200, supplier_list([card()])))
    monkeypatch.setattr(reevol, "_http_get", http)

    cards = reevol.find_suppliers_by_hs_code("3901", limit=5)

    assert len(cards) == 1
    assert http.calls == ["https://directory.test/api/v1/suppliers/by-hs-code/3901?limit=5"]


@pytest.mark.parametrize("hs", ["29", "3901", "291539"])
def test_two_four_and_six_digit_codes_are_all_hs_queries(hs):
    assert reevol.classify_query(hs) == ("hs_code", hs)


def test_cas_number_is_a_name_search_not_an_hs_code():
    """108-65-6 normalises to six digits but the dashes make it a CAS number."""
    mode, value = reevol.classify_query("108-65-6")
    assert mode == "name"
    assert value == "108-65-6"


def test_dotted_and_spaced_hs_codes_normalise():
    assert reevol.classify_query("2915.39") == ("hs_code", "291539")
    assert reevol.classify_query(" 2915 39 ") == ("hs_code", "291539")
    assert reevol.classify_query("HS 291539") == ("hs_code", "291539")
    assert reevol.classify_query("HSN: 29153300") == ("hs_code", "29153300")
    assert reevol.classify_query("HS Code 282300") == ("hs_code", "282300")
    assert reevol.classify_query("Tariff 3907.30") == ("hs_code", "390730")
    assert reevol.classify_query("3907300000") == ("hs_code", "39073000")
    assert reevol.classify_query("Epoxy Resin (HS 390730)") == ("hs_code", "390730")


def test_seven_digit_number_is_invalid_with_guidance():
    mode, _ = reevol.classify_query("2915390")
    assert mode == "invalid"


def test_company_name_goes_to_the_search_endpoint(monkeypatch):
    http = ScriptedHttp((200, supplier_list([card()])))
    monkeypatch.setattr(reevol, "_http_get", http)

    reevol.search_suppliers("acme chemicals", limit=3)

    assert http.calls == [
        "https://directory.test/api/v1/suppliers/search?query=acme+chemicals&limit=3"
    ]


def test_country_filter_and_limit_are_forwarded(monkeypatch):
    http = ScriptedHttp((200, supplier_list([])))
    monkeypatch.setattr(reevol, "_http_get", http)

    reevol.find_suppliers_by_hs_code("3901", country="India", business_type="manufacturer", limit=7)

    url = http.calls[0]
    assert "country=India" in url
    assert "businessType=manufacturer" in url
    assert "limit=7" in url


def test_invalid_length_is_reported_without_calling_upstream(monkeypatch):
    http = ScriptedHttp()
    monkeypatch.setattr(reevol, "_http_get", http)

    result = reevol.find_suppliers("2915390")

    assert result["mode"] == "invalid"
    assert result["results"] == []
    assert "2, 4, 6 or 8 digits" in result["note"]
    assert http.calls == []


def test_hs_code_validation_rejects_bad_input_before_an_upstream_call(monkeypatch):
    http = ScriptedHttp()
    monkeypatch.setattr(reevol, "_http_get", http)

    with pytest.raises(reevol.ReevolError) as err:
        reevol.find_suppliers_by_hs_code("not-a-code")
    assert err.value.status == 400
    assert http.calls == []


def test_short_name_is_rejected_before_an_upstream_call(monkeypatch):
    http = ScriptedHttp()
    monkeypatch.setattr(reevol, "_http_get", http)

    with pytest.raises(reevol.ReevolError) as err:
        reevol.search_suppliers("a")
    assert err.value.status == 400
    assert http.calls == []


# --- field mapping ----------------------------------------------------------


def test_cards_keep_only_published_fields(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((200, supplier_list([card()]))))

    cards = reevol.find_suppliers_by_hs_code("3901")

    assert set(cards[0]) == set(reevol.CARD_FIELDS)
    assert "internalScore" not in cards[0]
    assert not any(
        term in field.lower()
        for field in reevol.CARD_FIELDS
        for term in ("price", "quote", "currency", "unit")
    )
    assert cards[0]["legalNameEn"] == "Acme Chemicals Ltd"
    assert cards[0]["hsCodes"] == ["3901", "3902"]


def test_malformed_hs_codes_are_coerced_to_strings(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((200, supplier_list([card(hsCodes=[3901])]))))

    assert reevol.find_suppliers_by_hs_code("3901")[0]["hsCodes"] == ["3901"]


def test_non_list_hs_codes_become_empty(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((200, supplier_list([card(hsCodes=None)]))))

    assert reevol.find_suppliers_by_hs_code("3901")[0]["hsCodes"] == []


# --- empty and malformed payloads --------------------------------------------


def test_empty_results_are_an_empty_list(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((200, supplier_list([]))))

    assert reevol.find_suppliers_by_hs_code("291533") == []


def test_missing_results_key_yields_no_cards(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((200, raw({"unexpected": 1}))))

    assert reevol.find_suppliers("3901")["results"] == []


def test_non_dict_entries_are_dropped(monkeypatch):
    body = json.dumps({"results": [card(), None, "nonsense", 7]}).encode()
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((200, body)))

    cards = reevol.find_suppliers("3901")["results"]
    assert len(cards) == 1
    assert cards[0]["slug"] == "acme-chemicals"


def test_card_without_a_name_or_slug_is_dropped(monkeypatch):
    body = json.dumps({"results": [{"id": "x", "legalNameEn": None, "slug": None}]}).encode()
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((200, body)))

    assert reevol.find_suppliers("3901")["results"] == []


# --- error mapping -----------------------------------------------------------


def test_rate_limit_maps_to_429(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((429, b"{}")))

    with pytest.raises(reevol.ReevolError) as err:
        reevol.find_suppliers_by_hs_code("3901")
    assert err.value.status == 429
    assert err.value.kind == "rate_limit"
    assert "rate limit" in str(err.value).lower()


def test_auth_failure_maps_to_401(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((401, b"{}")))

    with pytest.raises(reevol.ReevolError) as err:
        reevol.find_suppliers_by_hs_code("3901")
    assert err.value.status == 401
    assert err.value.kind == "auth"


def test_key_tier_rejection_maps_to_403(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((403, b"{}")))

    with pytest.raises(reevol.ReevolError) as err:
        reevol.find_suppliers_by_hs_code("3901")
    assert err.value.status == 403


def test_upstream_5xx_maps_to_502(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((503, b"unavailable")))

    with pytest.raises(reevol.ReevolError) as err:
        reevol.find_suppliers_by_hs_code("3901")
    assert err.value.status == 502


def test_unparsable_body_maps_to_502(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((200, b"<html>not json</html>")))

    with pytest.raises(reevol.ReevolError) as err:
        reevol.find_suppliers_by_hs_code("3901")
    assert err.value.status == 502
    assert err.value.kind == "bad_response"


def test_timeout_maps_to_504(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", TimeoutHttp())

    with pytest.raises(reevol.ReevolError) as err:
        reevol.find_suppliers_by_hs_code("3901")
    assert err.value.status == 504


def test_failed_lookup_is_not_cached(monkeypatch):
    http = ScriptedHttp((429, b"{}"), (200, supplier_list([card()])))
    monkeypatch.setattr(reevol, "_http_get", http)

    with pytest.raises(reevol.ReevolError):
        reevol.find_suppliers_by_hs_code("3901")
    # The failure must not poison the cache: the next call still reaches out.
    reevol.find_suppliers_by_hs_code("3901")
    assert len(http.calls) == 2


# --- credential handling ------------------------------------------------------


def test_key_travels_only_in_the_authorization_header(monkeypatch):
    http = ScriptedHttp((200, supplier_list([])))
    monkeypatch.setattr(reevol, "_http_get", http)

    reevol.find_suppliers_by_hs_code("3901")

    assert http.headers[0]["authorization"] == f"Bearer {SECRET_KEY}"
    # The credential never appears in the URL (which would be logged).
    assert SECRET_KEY not in http.calls[0]
    assert "subscription-key" not in http.calls[0]


def test_results_never_contain_the_key(monkeypatch):
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((200, supplier_list([card()]))))

    payload = json.dumps(reevol.find_suppliers("3901"))
    assert SECRET_KEY not in payload
    assert "rsk_pub" not in payload


def test_key_is_optional_for_read_calls(monkeypatch):
    """The read endpoints work anonymously; the key only raises the limit."""
    monkeypatch.setattr(config, "REEVOL_API_KEY", "")
    http = ScriptedHttp((200, supplier_list([])))
    monkeypatch.setattr(reevol, "_http_get", http)

    reevol.find_suppliers_by_hs_code("3901")

    assert "authorization" not in http.headers[0]


# --- caching ------------------------------------------------------------------


def test_repeated_lookup_hits_the_in_process_cache(monkeypatch):
    http = ScriptedHttp((200, supplier_list([card()])), (200, supplier_list([card()])))
    monkeypatch.setattr(reevol, "_http_get", http)

    reevol.find_suppliers("3901")
    reevol.find_suppliers("3901")
    assert len(http.calls) == 1

    reevol.find_suppliers("3901", bust_cache=True)
    assert len(http.calls) == 2


def test_different_queries_do_not_share_a_cache_entry(monkeypatch):
    http = ScriptedHttp((200, supplier_list([])), (200, supplier_list([])))
    monkeypatch.setattr(reevol, "_http_get", http)

    reevol.find_suppliers("3901")
    reevol.find_suppliers("3902")

    assert len(http.calls) == 2


def test_expired_cache_entry_is_refetched(monkeypatch):
    http = ScriptedHttp((200, supplier_list([])), (200, supplier_list([])))
    monkeypatch.setattr(reevol, "_http_get", http)

    reevol.find_suppliers("3901")
    monkeypatch.setattr(config, "REEVOL_CACHE_TTL_SECONDS", 0.0)
    reevol.find_suppliers("3901")

    assert len(http.calls) == 2


# --- exact vs related matching ----------------------------------------------


def test_a_non_empty_response_without_the_exact_code_is_not_exact(monkeypatch):
    """The directory may answer a 6-digit code with 4-digit-only cards.

    None of them lists 291533 itself, so none may be labelled exact — the
    lookup widens to the heading and reports those cards as related instead.
    """
    answered_with = [
        card(id="broad-1", slug="broad-1", hsCodes=["2915"]),
        card(id="broad-2", slug="broad-2", hsCodes=["2916"]),
    ]
    wider = [
        card(id="broad-1", slug="broad-1", hsCodes=["2915"]),
        card(id="broad-3", slug="broad-3", hsCodes=["2915"]),
    ]
    http = ScriptedHttp((200, supplier_list(answered_with)), (200, supplier_list(wider)))
    monkeypatch.setattr(reevol, "_http_get", http)

    result = reevol.find_suppliers("291533")

    assert result["results"] == []
    assert result["match"] == "related"
    assert result["heading"] == "2915"
    assert [c["slug"] for c in result["related_results"]] == ["broad-1", "broad-3"]
    # The entered code survives; the heading is reported beside it, not instead.
    assert result["query"] == "291533"
    assert result["hs_code"] == "291533"
    assert "by-hs-code/291533" in http.calls[0]
    assert "by-hs-code/2915" in http.calls[1]


def test_cards_that_list_the_entered_code_are_the_exact_results(monkeypatch):
    """Only cards carrying the code themselves count as exact matches."""
    http = ScriptedHttp(
        (200, supplier_list([card(id="exact-one", slug="exact-one", hsCodes=["291533", "2915"])]))
    )
    monkeypatch.setattr(reevol, "_http_get", http)

    result = reevol.find_suppliers("291533")

    assert [c["slug"] for c in result["results"]] == ["exact-one"]
    assert result["match"] == "exact"
    assert result["related_results"] == []
    # Exact matches exist, so the heading is never fetched in the default mode.
    assert len(http.calls) == 1


def test_a_four_digit_heading_search_is_exact_and_never_widens(monkeypatch):
    """2915 is the heading itself: a plain exact search, no second call."""
    http = ScriptedHttp((200, supplier_list([card(hsCodes=["2915"])])))
    monkeypatch.setattr(reevol, "_http_get", http)

    result = reevol.find_suppliers("2915")

    assert result["match"] == "exact"
    assert result["heading"] is None
    assert result["related_results"] == []
    assert len(http.calls) == 1


def test_include_related_fetches_the_heading_beside_the_exact_results(monkeypatch):
    http = ScriptedHttp(
        (200, supplier_list([card(id="exact-one", slug="exact-one", hsCodes=["291533"])])),
        (
            200,
            supplier_list(
                [
                    card(id="exact-one", slug="exact-one", hsCodes=["291533"]),
                    card(id="heading-only", slug="heading-only", hsCodes=["2915"]),
                ]
            ),
        ),
    )
    monkeypatch.setattr(reevol, "_http_get", http)

    result = reevol.find_suppliers("291533", include_related=True)

    assert [c["slug"] for c in result["results"]] == ["exact-one"]
    assert [c["slug"] for c in result["related_results"]] == ["heading-only"]
    assert result["match"] == "exact"
    assert len(http.calls) == 2


def test_an_empty_four_digit_search_reports_no_match_without_a_second_call(monkeypatch):
    http = ScriptedHttp((200, supplier_list([])))
    monkeypatch.setattr(reevol, "_http_get", http)

    result = reevol.find_suppliers("9999")

    assert result["match"] == "none"
    assert result["results"] == []
    assert result["related_results"] == []
    assert len(http.calls) == 1


def test_the_entered_code_is_never_replaced_by_the_heading(monkeypatch):
    """Dots and spaces normalise for comparison; the term itself is kept."""
    http = ScriptedHttp((200, supplier_list([])), (200, supplier_list([card(hsCodes=["2915"])])))
    monkeypatch.setattr(reevol, "_http_get", http)

    result = reevol.find_suppliers(" 2915.33 ")

    assert result["query"] == "2915.33"
    assert result["hs_code"] == "291533"
    assert result["heading"] == "2915"
    assert result["match"] == "related"


def test_a_failed_heading_lookup_keeps_the_exact_results(monkeypatch):
    """Widening is enrichment: its failure never discards what already matched."""
    http = ScriptedHttp((200, supplier_list([card(hsCodes=["291533"])])), (502, b""))
    monkeypatch.setattr(reevol, "_http_get", http)

    result = reevol.find_suppliers("291533", include_related=True)

    assert result["match"] == "exact"
    assert len(result["results"]) == 1
    assert result["related_results"] == []


def test_a_failed_heading_lookup_is_reported_when_it_was_the_only_chance(monkeypatch):
    """With no exact results the heading was the whole point — surface the error."""
    http = ScriptedHttp((200, supplier_list([])), (429, b""))
    monkeypatch.setattr(reevol, "_http_get", http)

    with pytest.raises(reevol.ReevolError) as err:
        reevol.find_suppliers("291533")
    assert err.value.status == 429


def test_a_name_search_reports_no_hs_fields(monkeypatch):
    http = ScriptedHttp((200, supplier_list([card()])))
    monkeypatch.setattr(reevol, "_http_get", http)

    result = reevol.find_suppliers("acme chemicals")

    assert result["mode"] == "name"
    assert result["match"] == "name"
    assert result["hs_code"] is None
    assert result["heading"] is None
    assert result["related_results"] == []


# --- router contract -----------------------------------------------------------


def test_route_is_registered_under_the_expected_path():
    route = route_for("GET", "/api/finder/suppliers")
    assert route.endpoint is suppliers.finder_suppliers


def test_endpoint_requires_a_session(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(
        core_security,
        "user_from_request",
        lambda request, required=True: (_ for _ in ()).throw(HTTPException(401, "Sign in required")),
    )

    with pytest.raises(HTTPException) as err:
        suppliers.finder_suppliers(REQUEST, q="3901")
    assert err.value.status_code == 401


def test_response_carries_attribution_and_disclaimer(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1"})
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((200, supplier_list([card()]))))

    response = suppliers.finder_suppliers(REQUEST, q="3901", limit=5)

    assert response["mode"] == "hs_code"
    assert response["hs_code"] == "3901"
    # 3901 is a heading itself: exact results, nothing related beside them.
    assert response["match"] == "exact"
    assert response["heading"] is None
    assert response["related_results"] == []
    assert response["source"] == "Supplier directory"
    assert response["kind"] == "supplier_directory"
    assert "not a verified audit" in response["note"]
    assert response["key_configured"] is True
    assert SECRET_KEY not in json.dumps(response)


def test_invalid_mode_keeps_its_guidance_note(monkeypatch):
    """SOURCE_NOTE must not clobber the mode-specific note."""
    from fastapi import HTTPException

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1"})
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp())

    response = suppliers.finder_suppliers(REQUEST, q="2915390")

    assert response["mode"] == "invalid"
    assert "2, 4, 6 or 8 digits" in response["note"]
    # Attribution still present alongside the guidance.
    assert response["source"] == "Supplier directory"


def test_endpoint_maps_upstream_errors_to_http_status(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1"})
    monkeypatch.setattr(reevol, "_http_get", ScriptedHttp((429, b"{}")))

    with pytest.raises(HTTPException) as err:
        suppliers.finder_suppliers(REQUEST, q="3901")
    assert err.value.status_code == 429
    assert SECRET_KEY not in str(err.value.detail)


def test_country_and_limit_are_passed_through(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1"})
    http = ScriptedHttp((200, supplier_list([])))
    monkeypatch.setattr(reevol, "_http_get", http)

    suppliers.finder_suppliers(REQUEST, q="3901", country="India", business_type="manufacturer", limit=9)

    assert "country=India" in http.calls[0]
    assert "businessType=manufacturer" in http.calls[0]
    assert "limit=9" in http.calls[0]


def test_include_related_is_forwarded_and_reported_separately(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(core_security, "user_from_request", lambda request, required=True: {"id": "u1"})
    http = ScriptedHttp(
        (200, supplier_list([card(id="exact-one", slug="exact-one", hsCodes=["291533"])])),
        (200, supplier_list([card(id="wider", slug="wider", hsCodes=["2915"])])),
    )
    monkeypatch.setattr(reevol, "_http_get", http)

    response = suppliers.finder_suppliers(REQUEST, q="291533", include_related=True)

    assert response["hs_code"] == "291533"
    assert response["heading"] == "2915"
    assert response["match"] == "exact"
    assert [c["slug"] for c in response["results"]] == ["exact-one"]
    assert [c["slug"] for c in response["related_results"]] == ["wider"]
    assert len(http.calls) == 2


def test_url_path_is_scoped_to_the_configured_base_url(monkeypatch):
    """The client never drifts off the configured host."""
    http = ScriptedHttp((200, supplier_list([])))
    monkeypatch.setattr(reevol, "_http_get", http)

    reevol.find_suppliers_by_hs_code("3901")

    parsed = urlparse(http.calls[0])
    assert (parsed.scheme, parsed.netloc) == ("https", "directory.test")
    assert parsed.path.startswith("/api/v1/suppliers/")


def test_8_digit_hsn_code_requires_all_eight_digits_for_exact_match(monkeypatch):
    assert reevol.classify_query("29153300") == ("hs_code", "29153300")
    assert reevol.classify_query("2915.33.00") == ("hs_code", "29153300")
    assert reevol.classify_query(" 2915 33 00 ") == ("hs_code", "29153300")

    http = ScriptedHttp(
        (200, supplier_list([card(id="exact-8", slug="exact-8", hsCodes=["29153300"])]))
    )
    monkeypatch.setattr(reevol, "_http_get", http)
    result = reevol.find_suppliers("29153300")

    assert result["mode"] == "hs_code"
    assert result["hs_code"] == "29153300"
    assert result["heading"] == "2915"
    assert len(result["results"]) == 1
    assert result["results"][0]["slug"] == "exact-8"
    assert result["hs6_results"] == []


def test_8_digit_hsn_classifies_6_digit_profiles_as_hs6(monkeypatch):
    http = ScriptedHttp(
        (200, supplier_list([card(id="sub-6", slug="sub-6", hsCodes=["2915.33"])])),
        (200, supplier_list([])),
    )
    monkeypatch.setattr(reevol, "_http_get", http)
    result = reevol.find_suppliers("29153300")

    assert result["results"] == []
    assert [c["slug"] for c in result["hs6_results"]] == ["sub-6"]
    assert result["match"] == "hs6"


def test_8_digit_hsn_code_fallback_on_upstream_400(monkeypatch):
    """If upstream rejects 8 digits with 400, it falls back to 6 digits."""
    http = ScriptedHttp(
        (400, b'{"error": "bad hs"}'),
        (200, supplier_list([card(id="sub-6", slug="sub-6", hsCodes=["291533"])])),
        (200, supplier_list([])),
    )
    monkeypatch.setattr(reevol, "_http_get", http)
    result = reevol.find_suppliers("29153300")

    assert result["mode"] == "hs_code"
    assert result["hs_code"] == "29153300"
    assert result["results"] == []
    assert [c["slug"] for c in result["hs6_results"]] == ["sub-6"]


def test_cards_normalises_chinese_cities_to_english():
    cards = reevol._cards({
        "results": [
            card(id="c1", slug="s1", hqCity="西安市"),
            card(id="c2", slug="s2", hqCity="牡丹江市"),
            card(id="c3", slug="s3", hqCity="Shenzhen"),
            card(id="c4", slug="s4", hqCity="北京市"),
        ]
    })
    assert cards[0]["hqCity"] == "Xi'an"
    assert cards[1]["hqCity"] == "Mudanjiang"
    assert cards[2]["hqCity"] == "Shenzhen"
    assert cards[3]["hqCity"] == "Beijing"


