"""UN Comtrade API client for Market Radar → Price vs China.

Implements the official "Get final data" endpoint documented at
https://comtradeapi.un.org/ (same routes and parameter names as UN Comtrade's
own python package ``comtradeapicall``):

    GET {base}/data/v1/get/{typeCode}/{freqCode}/{clCode}
        reporterCode, period, cmdCode, flowCode, partnerCode, partner2Code,
        motCode, maxRecords, format=JSON, breakdownMode=classic,
        includeDesc, subscription-key

Response envelope: ``{"data": [record, ...], "count": n}``. Record fields are
the published Comtrade data items (see comtradeapi.un.org reference
``TradeDataItems.json``), e.g. ``period``, ``cmdCode``, ``cmdDesc``,
``reporterDesc``, ``partnerDesc``, ``flowDesc``, ``primaryValue``, ``qty``,
``qtyUnitAbbr``, ``netWgt``, ``cifValue``, ``fobValue``.

This module owns every concern that touches the upstream API (keys, timeouts,
retries, throttling, caching, error taxonomy). Routers never see a key.

Error taxonomy (``ComtradeError.status`` maps to an HTTP status for the router):
    not_configured  503  no API key in the environment
    invalid_request 400  bad local parameters (validated before any call)
    auth            502  upstream rejected the key (HTTP 401/403)
    rate_limited    503  upstream 429 after retries
    timeout         504  upstream did not answer in time
    upstream        502  any other upstream failure / malformed payload
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

import config

log = logging.getLogger("comtrade")

SOURCE_NAME = "UN Comtrade"
SOURCE_URL = "https://comtradeapi.un.org/"

# Trade values in Comtrade are expressed in US dollars.
TRADE_CURRENCY = "USD"

# --- small validation helpers shared with the router ----------------------

FLOW_CODES = {"M": "Imports", "X": "Exports", "R": "Re-exports", "I": "Re-imports"}
FREQ_CODES = {"A": "Annual", "M": "Monthly"}
CLASSIFICATIONS = {"HS", "HS6", "SITC", "BEC"}
REPORTER_CODE_RE = re.compile(r"^[0-9]{1,3}$")
HS_CODE_RE = re.compile(r"^(TOTAL|[0-9]{2,12}|[0-9]{2,12}_[0-9]{2,12})$")
PERIOD_RE = re.compile(r"^([0-9]{4}|[0-9]{6})$")


def clean_hs_code(code: str | None) -> str:
    """Normalize any HS code variant: strip prefixes (HS/HSN), remove dots, dashes, spaces, pad odd-length codes."""
    if not code:
        return ""
    val = code.strip()
    if val.upper() == "TOTAL":
        return "TOTAL"
    if "_" in val:
        parts = [re.sub(r"\D", "", p) for p in val.split("_", 1)]
        return f"{parts[0]}_{parts[1]}"
    val = re.sub(r"^(?:hs\s*code|hsn\s*code|hs|hsn|tariff|code)\s*[:#\-]?\s*", "", val, flags=re.IGNORECASE)
    digits = re.sub(r"\D", "", val)
    if len(digits) in (1, 3, 5):
        digits = digits.zfill(len(digits) + 1)
    return digits


class ComtradeError(Exception):
    """Upstream or configuration failure; carries an HTTP status for routing."""

    def __init__(self, status: int, message: str, kind: str = "upstream"):
        super().__init__(message)
        self.status = status
        self.kind = kind


def validate_query(
    *,
    hs_code: str,
    reporter_code: str,
    flow_code: str,
    period: str,
    partner_code: str | None = None,
    classification: str = "HS",
) -> None:
    """Raise ComtradeError(400) for parameters Comtrade would reject."""
    clean_hs = clean_hs_code(hs_code)
    if not HS_CODE_RE.fullmatch(clean_hs):
        raise ComtradeError(400, "HS/HSN code must be 2-8 digits, TOTAL, or omitted", "invalid_request")
    if "," in (reporter_code or ""):
        # One upstream call may carry several reporters (comma-joined).
        validate_reporter_codes((reporter_code or "").split(","))
    elif not REPORTER_CODE_RE.fullmatch(reporter_code or ""):
        raise ComtradeError(400, "Reporter must be a 1-3 digit Comtrade country code", "invalid_request")
    if partner_code not in (None, "") and not REPORTER_CODE_RE.fullmatch(partner_code):
        raise ComtradeError(400, "Partner must be a 1-3 digit Comtrade country code", "invalid_request")
    if flow_code not in FLOW_CODES:
        raise ComtradeError(400, f"Flow must be one of {', '.join(sorted(FLOW_CODES))}", "invalid_request")
    if classification not in CLASSIFICATIONS:
        raise ComtradeError(400, "Classification must be one of " + ", ".join(sorted(CLASSIFICATIONS)), "invalid_request")
    for one in (period or "").split(","):
        one = one.strip()
        if not PERIOD_RE.fullmatch(one):
            raise ComtradeError(
                400,
                "Period must be YYYY (annual) or YYYYMM (monthly), comma-separated",
                "invalid_request",
            )
        if len(one) == 6 and not 1 <= int(one[4:6]) <= 12:
            raise ComtradeError(400, "Monthly period must have a month between 01 and 12", "invalid_request")


# One upstream request may carry many reporter codes (Comtrade accepts a
# comma-separated list), which is how the "all countries" price list is pulled
# in a handful of calls instead of one call per country.
MAX_REPORTERS_PER_REQUEST = 400


def validate_reporter_codes(codes: list[str]) -> list[str]:
    """Clean and validate a multi-reporter list; returns deduped codes.

    Raises ComtradeError(400) when any code is not a 1-3 digit Comtrade area
    code, when the list is empty, or when it is larger than one request allows.
    """
    cleaned: list[str] = []
    for code in codes or []:
        text = str(code).strip()
        if not REPORTER_CODE_RE.fullmatch(text):
            raise ComtradeError(400, "Each reporter must be a 1-3 digit Comtrade country code", "invalid_request")
        if text not in cleaned:
            cleaned.append(text)
    if not cleaned:
        raise ComtradeError(400, "At least one reporter country is required", "invalid_request")
    if len(cleaned) > MAX_REPORTERS_PER_REQUEST:
        raise ComtradeError(
            400,
            f"Too many reporter countries in one request (max {MAX_REPORTERS_PER_REQUEST})",
            "invalid_request",
        )
    return cleaned


# --- upstream transport (the only place a key leaves the process) ---------

# Tests monkeypatch this hook: (url, headers, timeout) -> (status, body_bytes).
HttpHook = Callable[[str, dict[str, str], float], tuple[int, bytes]]


def _urllib_http_get(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:  # non-2xx still has a body
        return error.code, error.read()


_http_get: HttpHook = _urllib_http_get

# Throttle + cache state (single process; uvicorn runs one worker per container).
_throttle_lock = threading.Lock()
_last_request_at = 0.0
_response_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _select_keys() -> list[tuple[str, str]]:
    """Ordered (label, key) pairs to try, per the configured key policy."""
    primary = config.UN_COMTRADE_API_KEY or config.COMTRADE_PRIMARY_API_KEY
    secondary = config.COMTRADE_SECONDARY_API_KEY
    mode = config.COMTRADE_KEY_MODE
    if mode == "secondary":
        if secondary:
            return [("secondary", secondary)]
        return [("un_comtrade", config.UN_COMTRADE_API_KEY)] if config.UN_COMTRADE_API_KEY else []
    if mode == "primary":
        return [("primary", primary)] if primary else []
    # fallback: primary first, secondary only for authentication failures.
    keys = []
    if primary:
        keys.append(("primary", primary))
    if secondary:
        keys.append(("secondary", secondary))
    return keys


def _cache_key(path: str, params: dict[str, Any]) -> str:
    safe = {k: v for k, v in sorted(params.items()) if k != "subscription-key"}
    return hashlib.sha256(f"{path}?{urllib.parse.urlencode(safe)}".encode()).hexdigest()


def _throttle() -> None:
    """Minimum spacing between upstream calls (polite rate limiting)."""
    global _last_request_at
    interval = max(0.0, config.COMTRADE_MIN_REQUEST_INTERVAL)
    with _throttle_lock:
        wait = _last_request_at + interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request_at = time.monotonic()


def _get_json(path: str, params: dict[str, Any], key_label: str, key: str | None) -> dict[str, Any]:
    """One authenticated upstream GET with retries; never logs the key or URL query."""
    url = config.COMTRADE_BASE_URL + path + "?" + urllib.parse.urlencode(params)
    headers = {"Accept": "application/json"}
    if key:
        headers["Ocp-Apim-Subscription-Key"] = key
    retries = max(0, config.COMTRADE_MAX_RETRIES)
    for attempt in range(retries + 1):
        _throttle()
        retry_after: float | None = None
        try:
            status, body = _http_get(url, headers, config.COMTRADE_TIMEOUT_SECONDS)
        except TimeoutError:
            if attempt < retries:
                continue
            raise ComtradeError(504, "UN Comtrade did not respond in time", "timeout") from None
        except urllib.error.URLError:
            if attempt < retries:
                continue
            raise ComtradeError(504, "Could not reach UN Comtrade", "timeout") from None
        except OSError:
            if attempt < retries:
                continue
            raise ComtradeError(504, "Could not reach UN Comtrade", "timeout") from None

        if status == 429:
            retry_after = _retry_after_seconds(body)
            allow_secondary = (
                config.COMTRADE_SECONDARY_ON_RATE_LIMIT
                and key_label == "primary"
                and config.COMTRADE_SECONDARY_API_KEY
            )
            if allow_secondary:
                log.warning("UN Comtrade rate limit on primary key; policy allows one secondary-key retry")
                return _get_json(path, params, "secondary", config.COMTRADE_SECONDARY_API_KEY)
            if attempt < retries and (retry_after is None or retry_after <= 10):
                time.sleep(retry_after if retry_after is not None else 2 ** attempt)
                continue
            raise ComtradeError(503, "UN Comtrade rate limit reached; try again later", "rate_limited")

        if status in (401, 403):
            # Authentication failure: try the other key only in fallback mode.
            raise ComtradeError(502, f"UN Comtrade rejected the {key_label} API key (HTTP {status})", "auth")

        if status == 400 or status == 422:
            raise ComtradeError(
                400,
                "UN Comtrade rejected the query (check the HS code, country codes and period)",
                "invalid_request",
            )

        if status != 200:
            if attempt < retries and 500 <= status < 600:
                time.sleep(2 ** attempt)
                continue
            raise ComtradeError(502, f"UN Comtrade returned HTTP {status}", "upstream")

        try:
            payload = json.loads(body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ComtradeError(502, "UN Comtrade returned an unexpected payload", "upstream") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ComtradeError(502, "UN Comtrade returned an unexpected payload", "upstream")
        return payload
    raise ComtradeError(502, "UN Comtrade request failed after retries", "upstream")


def _retry_after_seconds(body: bytes) -> float | None:
    try:
        text = body.decode("utf-8", "replace")
        marker = text.lower().find("retry-after")
        if marker < 0:
            return None
        digits = "".join(ch if ch.isdigit() else " " for ch in text[marker : marker + 40]).split()
        return min(30.0, float(digits[0])) if digits else None
    except (ValueError, IndexError):
        return None


def fetch_final_data(
    *,
    period: str,
    reporter_code: str,
    cmd_code: str,
    flow_code: str,
    partner_code: str | None = None,
    classification: str = "HS",
    freq_code: str | None = None,
    partner2_code: str | None = None,
    mot_code: str | None = None,
    max_records: int | None = None,
    bust_cache: bool = False,
    allow_preview: bool = True,
) -> dict[str, Any]:
    """Fetch final (aggregated) trade data. Returns the {"data", "count"} envelope.

    ``freq_code`` defaults to annual ("A") unless the period looks monthly.
    Results are cached in-process for COMTRADE_CACHE_TTL_SECONDS so repeated
    syncs of the same slice do not burn API quota.
    """
    cmd_code = clean_hs_code(cmd_code)
    validate_query(
        hs_code=cmd_code,
        reporter_code=reporter_code,
        flow_code=flow_code,
        period=period,
        partner_code=partner_code,
        classification=classification,
    )
    keys = _select_keys()
    if not keys and not allow_preview:
        raise ComtradeError(503, "UN Comtrade is not configured", "not_configured")
    freq = freq_code or ("M" if all(len(p.strip()) == 6 for p in period.split(",")) else "A")
    # The public preview API is keyless and permits one period per request.
    # Split multi-period requests into separate preview calls when no key exists.
    if not keys and len([p for p in period.split(",") if p.strip()]) > 1:
        combined: list[dict[str, Any]] = []
        for single_period in [p.strip() for p in period.split(",") if p.strip()]:
            response = fetch_final_data(
                period=single_period, reporter_code=reporter_code, cmd_code=cmd_code,
                flow_code=flow_code, partner_code=partner_code, classification=classification,
                freq_code=freq, partner2_code=partner2_code, mot_code=mot_code,
                max_records=max_records, bust_cache=bust_cache,
            )
            combined.extend(response.get("data", []))
        return {"count": len(combined), "data": combined}
    preview = not keys
    path = (f"/public/v1/preview/C/{freq}/{classification}" if preview
            else f"/data/v1/get/C/{freq}/{classification}")
    params: dict[str, Any] = {
        "reporterCode": reporter_code,
        "period": period,
        "cmdCode": cmd_code,
        "flowCode": flow_code,
    }
    if not preview:
        params.update({
            "maxRecords": min(max_records or config.COMTRADE_MAX_RECORDS, config.COMTRADE_MAX_RECORDS),
            "format": "JSON", "breakdownMode": "classic", "includeDesc": "true",
        })
    if partner_code not in (None, ""):
        params["partnerCode"] = partner_code
    if partner2_code not in (None, ""):
        params["partner2Code"] = partner2_code
    if mot_code not in (None, ""):
        params["motCode"] = mot_code

    ck = _cache_key(path, params)
    if not bust_cache:
        hit = _response_cache.get(ck)
        if hit and time.monotonic() - hit[0] < config.COMTRADE_CACHE_TTL_SECONDS:
            return hit[1]

    # Primary first; on authentication failure, fall back to the secondary key
    # (only when the configured key mode is "fallback").
    last_error: ComtradeError | None = None
    if preview:
        return _get_json(path, params, "public preview", None)
    for index, (label, key) in enumerate(keys):
        try:
            payload = _get_json(path, params, label, key)
        except ComtradeError as error:
            if error.kind != "auth":
                raise
            last_error = error
            if index == len(keys) - 1:
                log.error("UN Comtrade authentication failed on the %s key", label)
                raise ComtradeError(
                    502,
                    "UN Comtrade rejected the configured API key(s); check the subscription keys",
                    "auth",
                ) from None
            log.warning("UN Comtrade rejected the %s key; trying the next configured key", label)
            continue
        _response_cache[ck] = (time.monotonic(), payload)
        return payload
    raise last_error or ComtradeError(503, "UN Comtrade is not configured", "not_configured")


# --- official country reference --------------------------------------------

# Public file, no subscription key required: the official UN Comtrade reporter
# list (M49 codes + ISO alpha-2/alpha-3). Partners use the same code space.
REFERENCE_URL = "https://comtradeapi.un.org/files/v1/app/reference/Reporters.json"
# The API's documented code for "all partners combined".
WORLD_PARTNER_CODE = "0"


def fetch_reference_countries(timeout: float | None = None) -> list[dict[str, Any]]:
    """Download the official reporter list from the public Comtrade reference file.

    No API key is used or needed here, so this never consumes the paid
    subscription quota. Raises :class:`ComtradeError` when the file cannot be
    read; callers decide whether to fall back to cached rows.
    """
    limit = timeout if timeout is not None else config.COMTRADE_TIMEOUT_SECONDS
    _throttle()
    status, body = _http_get(REFERENCE_URL, {}, limit)
    if status != 200:
        raise ComtradeError(502, f"UN Comtrade reference file returned HTTP {status}", "upstream")
    try:
        payload = json.loads(body.decode("utf-8"))
        results = payload["results"]
    except (ValueError, KeyError, TypeError, UnicodeDecodeError) as error:
        raise ComtradeError(502, "UN Comtrade reference file was not in the expected shape", "upstream") from error

    countries: list[dict[str, Any]] = []
    for entry in results:
        if not isinstance(entry, dict):
            continue
        code = entry.get("reporterCode")
        name = entry.get("reporterDesc") or entry.get("text")
        if code is None or not name:
            continue
        countries.append(
            {
                "code": str(code),
                "name": str(name).strip(),
                "iso2": (entry.get("reporterCodeIsoAlpha2") or None),
                "iso3": (entry.get("reporterCodeIsoAlpha3") or None),
                "is_group": 1 if entry.get("isGroup") else 0,
            }
        )
    countries.sort(key=lambda c: c["name"])
    return countries


# --- normalisation ---------------------------------------------------------


def _num(value: Any) -> float | None:
    if value in (None, "", 0, "0"):
        return None if value in (None, "") else 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def compute_unit_value(trade_value_usd: float | None, net_wgt_kg: float | None) -> tuple[float | None, str]:
    """Trade unit value = trade value / net weight, in US$ per tonne.

    Only computed when both operands exist and the weight is positive;
    otherwise the reason is recorded so the UI can say why it is blank.
    """
    if trade_value_usd is None or trade_value_usd <= 0:
        return None, "missing_trade_value"
    if net_wgt_kg is None:
        return None, "missing_net_weight"
    if net_wgt_kg <= 0:
        return None, "invalid_net_weight"
    return round(trade_value_usd / net_wgt_kg * 1000, 2), "trade_value/net_weight"


def normalize_record(raw: dict[str, Any]) -> dict[str, Any]:
    """Map one Comtrade record onto the comtrade_trades storage schema."""
    period = str(raw.get("period") or "").strip()
    ref_year = raw.get("refYear")
    ref_month = raw.get("refMonth")
    if not period and ref_year:
        period = str(ref_year) if raw.get("freqCode") != "M" else f"{ref_year}{int(ref_month):02d}" if ref_month else str(ref_year)
    try:
        ref_year_i = int(ref_year) if ref_year not in (None, "") else (int(period[:4]) if len(period) >= 4 else None)
    except (TypeError, ValueError):
        ref_year_i = None
    try:
        ref_month_i = int(ref_month) if ref_month not in (None, "") else (int(period[4:6]) if len(period) == 6 else None)
    except (TypeError, ValueError):
        ref_month_i = None

    trade_value = _num(raw.get("primaryValue"))
    net_wgt = _num(raw.get("netWgt"))
    unit_value, basis = compute_unit_value(trade_value, net_wgt)

    def text(key: str) -> str | None:
        value = raw.get(key)
        return str(value) if value not in (None, "") else None

    dataset_code = text("datasetCode")
    row_id = dataset_code or "ct_" + hashlib.sha1(
        "|".join(
            [
                text("classificationCode") or "HS",
                text("cmdCode") or "",
                text("reporterCode") or "",
                text("partnerCode") or "",
                text("flowCode") or "",
                period,
                text("customsCode") or "TOTAL",
                text("motCode") or "TOTAL",
            ]
        ).encode()
    ).hexdigest()[:24]

    return {
        "id": row_id,
        "source": SOURCE_NAME,
        "source_url": SOURCE_URL,
        "dataset_code": dataset_code,
        "classification_code": text("classificationCode") or "HS",
        "cmd_code": text("cmdCode") or "",
        "cmd_desc": text("cmdDesc"),
        "reporter_code": text("reporterCode") or "",
        "reporter_name": text("reporterDesc"),
        "partner_code": text("partnerCode") or "",
        "partner_name": text("partnerDesc"),
        "flow_code": text("flowCode") or "",
        "flow_desc": text("flowDesc"),
        "freq_code": text("freqCode") or ("M" if len(period) == 6 else "A"),
        "period": period,
        "ref_year": ref_year_i,
        "ref_month": ref_month_i,
        "trade_value_usd": trade_value,
        "qty": _num(raw.get("qty")),
        "qty_unit_code": text("qtyUnitCode"),
        "qty_unit": text("qtyUnitAbbr"),
        "net_wgt_kg": net_wgt,
        "cif_value_usd": _num(raw.get("cifValue")),
        "fob_value_usd": _num(raw.get("fobValue")),
        "currency": TRADE_CURRENCY,
        "unit_value_usd_per_t": unit_value,
        "unit_value_basis": basis,
        "is_aggregate": bool(raw.get("isAggregate")) if raw.get("isAggregate") is not None else None,
    }
