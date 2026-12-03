"""Live country-level buyer/supplier unit-value benchmarks from Comtrade."""

from __future__ import annotations

import math
import re
import threading
import time
from collections import defaultdict
from typing import Any

import config
from core import comtrade

MAX_MONTHS_PER_QUERY = 120
DATE_RE = re.compile(r"^(\d{4})-(\d{2})$")
HS_INPUT_RE = re.compile(r"^[0-9.\s]+$")
_cache_lock = threading.Lock()
_benchmark_cache: dict[tuple[str, ...], tuple[float, dict[str, Any]]] = {}


def _month(value: str) -> tuple[int, int]:
    match = DATE_RE.fullmatch(value or "")
    if not match:
        raise comtrade.ComtradeError(400, "Date range must use YYYY-MM values", "invalid_request")
    year, month = int(match.group(1)), int(match.group(2))
    if not 1 <= month <= 12 or year < 1900:
        raise comtrade.ComtradeError(400, "Date range contains an invalid month", "invalid_request")
    return year, month


def _periods(date_from: str, date_to: str, frequency: str) -> tuple[list[str], str]:
    start_y, start_m = _month(date_from)
    end_y, end_m = _month(date_to)
    if (start_y, start_m) > (end_y, end_m):
        raise comtrade.ComtradeError(400, "Start date must be on or before end date", "invalid_request")
    months: list[tuple[int, int]] = []
    y, m = start_y, start_m
    while (y, m) <= (end_y, end_m):
        months.append((y, m))
        if len(months) > MAX_MONTHS_PER_QUERY:
            raise comtrade.ComtradeError(400, "Date range is limited to 120 months", "invalid_request")
        m += 1
        if m == 13:
            y, m = y + 1, 1

    if frequency == "yearly":
        return [str(year) for year in range(start_y, end_y + 1)], "A"
    return [f"{year}{month:02d}" for year, month in months], "M"


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _period_label(raw: dict[str, Any], frequency: str) -> str | None:
    period = str(raw.get("period") or "").strip()
    if not period:
        year, month = raw.get("refYear"), raw.get("refMonth")
        if year is None:
            return None
        period = str(year) if frequency == "yearly" else f"{int(year)}{int(month):02d}" if month else ""
    if frequency == "quarterly":
        if len(period) != 6 or not period.isdigit():
            return None
        month = int(period[4:6])
        if not 1 <= month <= 12:
            return None
        return f"{period[:4]}-Q{(month - 1) // 3 + 1}"
    if frequency == "yearly":
        return period[:4] if period[:4].isdigit() else None
    return f"{period[:4]}-{period[4:6]}" if len(period) == 6 and period.isdigit() else period


def _unit(raw: dict[str, Any]) -> str | None:
    abbreviation = raw.get("qtyUnitAbbr")
    if abbreviation is not None and str(abbreviation).strip():
        return str(abbreviation).strip()
    code = raw.get("qtyUnitCode")
    if code not in (None, "", -1, "-1"):
        return f"UN unit code {code}"
    return None


def _aggregate_period(label: str, records: list[dict[str, Any]], requested_hs: str, query_hs: str) -> dict[str, Any]:
    values = [_number(row.get("primaryValue")) for row in records]
    quantities = [_number(row.get("qty")) for row in records]
    units = [_unit(row) for row in records]
    value = round(sum(v for v in values if v is not None), 2) if values and all(v is not None for v in values) else None
    same_unit = bool(units) and units[0] is not None and all(unit == units[0] for unit in units)
    quantity = round(sum(q for q in quantities if q is not None), 6) if same_unit and all(q is not None and q > 0 for q in quantities) else None
    unit_value = round(value / quantity, 6) if value is not None and quantity is not None and quantity > 0 else None
    first = records[0]
    return {
        "period": label,
        "reporter_code": str(first.get("reporterCode") or ""),
        "reporter_name": first.get("reporterDesc"),
        "partner_code": str(first.get("partnerCode") or ""),
        "partner_name": first.get("partnerDesc"),
        "hs_code": str(first.get("cmdCode") or query_hs),
        "classification_code": str(first.get("classificationCode") or "HS"),
        "trade_value_usd": value,
        "quantity": quantity,
        "quantity_unit": units[0] if same_unit else None,
        "unit_value_usd": unit_value,
        "unit_value_unavailable_reason": None if unit_value is not None else "Unit value unavailable",
        "record_count": len(records),
    }


def fetch_benchmark(
    *,
    hs_code: str,
    reporter_code: str,
    partner_code: str,
    side: str,
    frequency: str,
    date_from: str,
    date_to: str,
    bust_cache: bool = False,
) -> dict[str, Any]:
    """Fetch and aggregate actual Comtrade records for a reporter/partner slice."""
    entered = (hs_code or "").strip()
    if not HS_INPUT_RE.fullmatch(entered):
        raise comtrade.ComtradeError(400, "HS/HSN code must contain digits, spaces or dots only", "invalid_request")
    normalized = re.sub(r"[.\s]", "", entered)
    if len(normalized) not in (2, 4, 6, 8):
        raise comtrade.ComtradeError(400, "HS/HSN code must be 2, 4, 6 or 8 digits", "invalid_request")
    if side not in ("buyer", "supplier"):
        raise comtrade.ComtradeError(400, "Side must be buyer or supplier", "invalid_request")
    if not comtrade.REPORTER_CODE_RE.fullmatch(str(reporter_code or "")):
        raise comtrade.ComtradeError(400, "Reporter country code must be a 1-3 digit UN M49 code", "invalid_request")
    if not comtrade.REPORTER_CODE_RE.fullmatch(str(partner_code or "")):
        raise comtrade.ComtradeError(400, "Partner country code must be a 1-3 digit UN M49 code", "invalid_request")
    if frequency not in ("monthly", "quarterly", "yearly"):
        raise comtrade.ComtradeError(400, "Frequency must be monthly, quarterly or yearly", "invalid_request")
    flow = "M" if side == "buyer" else "X"
    periods, api_frequency = _periods(date_from, date_to, frequency)

    # An Indian HSN8 is represented only by its unchanged leading HS6 prefix
    # for this standard HS dataset; the response and UI preserve and disclose
    # the original code and the exact query code separately.
    query_code = normalized[:6] if len(normalized) == 8 else normalized
    cache_key = (normalized, query_code, reporter_code, partner_code, flow, frequency, date_from, date_to)
    with _cache_lock:
        cached = _benchmark_cache.get(cache_key)
        if not bust_cache and cached and time.monotonic() - cached[0] < config.BUYER_BENCHMARK_CACHE_TTL_SECONDS:
            return cached[1]
    payload = comtrade.fetch_final_data(
        period=",".join(periods),
        reporter_code=reporter_code,
        partner_code=partner_code,
        partner2_code="0",
        mot_code="0",
        cmd_code=query_code,
        flow_code=flow,
        classification="HS",
        freq_code=api_frequency,
        bust_cache=bust_cache,
    )
    raw_rows = [row for row in payload.get("data", []) if isinstance(row, dict)]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in raw_rows:
        label = _period_label(row, frequency)
        if label:
            groups[label].append(row)
    rows = [_aggregate_period(label, grouped, normalized, query_code) for label, grouped in sorted(groups.items())]

    values = [row["trade_value_usd"] for row in rows]
    units = {row["quantity_unit"] for row in rows if row["quantity_unit"]}
    all_values = bool(rows) and all(value is not None for value in values)
    all_quantities = bool(rows) and all(row["quantity"] is not None for row in rows) and len(units) == 1
    total_value = round(sum(values), 2) if all_values else None
    total_quantity = round(sum(row["quantity"] for row in rows), 6) if all_quantities else None
    total_unit_value = round(total_value / total_quantity, 6) if total_value is not None and total_quantity and total_quantity > 0 else None
    result = {
        "entered_hs_code": entered,
        "normalized_hs_code": normalized,
        "query_hs_code": query_code,
        "hs6_fallback": len(normalized) == 8,
        "mapping_notice": (
            f"Indian HSN8 {normalized} was queried using the leading six digits {query_code} as an HS6 fallback. "
            "UN Comtrade results do not establish an exact 8-digit tariff-item match."
            if len(normalized) == 8 else None
        ),
        "side": side,
        "flow_code": flow,
        "frequency": frequency,
        "date_from": date_from,
        "date_to": date_to,
        "reporter_code": reporter_code,
        "partner_code": partner_code,
        "currency": "USD",
        "summary": {
            "trade_value_usd": total_value,
            "quantity": total_quantity,
            "quantity_unit": next(iter(units)) if len(units) == 1 else None,
            "unit_value_usd": total_unit_value,
        },
        "rows": rows,
        "source": comtrade.SOURCE_NAME,
        "source_url": comtrade.SOURCE_URL,
        "note": (
            "Country-level historical trade unit value, not a buyer's or supplier's company price. "
            "Trade values use UN Comtrade primaryValue (USD); quantity must have a reported positive value "
            "and identified unit. Import and export valuation bases may differ by reporter and period."
        ),
        "upstream_count": payload.get("count"),
    }
    with _cache_lock:
        _benchmark_cache[cache_key] = (time.monotonic(), result)
    return result
