"""Persistence for UN Comtrade trade statistics.

Transforms upstream records (see core/comtrade.py) into the comtrade_trades
rows, upserts them on the natural key so repeated syncs never duplicate, and
serves the filtered/paginated queries the Price vs China tab needs.

Everything here is plain SQL against the pooled connection (matching the rest
of the backend); no ORM. Numeric columns are returned as Decimal by psycopg, so
query helpers convert to float/None for JSON.
"""

from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

import config
from core import comtrade, db

# Columns returned to the API. Kept explicit so a schema change cannot leak
# internals and so numeric conversion stays in one place.
_SELECT_COLUMNS = """
    id, source, source_url, dataset_code, classification_code, cmd_code, cmd_desc,
    reporter_code, reporter_name, partner_code, partner_name, flow_code, flow_desc,
    freq_code, period, ref_year, ref_month, trade_value_usd, qty, qty_unit_code,
    qty_unit, net_wgt_kg, cif_value_usd, fob_value_usd, currency,
    unit_value_usd_per_t, unit_value_basis, is_aggregate, fetched_at, updated_at
"""

# Columns that psycopg returns as Decimal; converted for JSON.
_NUMERIC_COLUMNS = {
    "trade_value_usd",
    "qty",
    "net_wgt_kg",
    "cif_value_usd",
    "fob_value_usd",
    "unit_value_usd_per_t",
}

_INSERT_COLUMNS = [
    "id",
    "source",
    "source_url",
    "dataset_code",
    "classification_code",
    "cmd_code",
    "cmd_desc",
    "reporter_code",
    "reporter_name",
    "partner_code",
    "partner_name",
    "flow_code",
    "flow_desc",
    "freq_code",
    "period",
    "ref_year",
    "ref_month",
    "trade_value_usd",
    "qty",
    "qty_unit_code",
    "qty_unit",
    "net_wgt_kg",
    "cif_value_usd",
    "fob_value_usd",
    "currency",
    "unit_value_usd_per_t",
    "unit_value_basis",
    "is_aggregate",
]

# The natural key that makes re-syncs idempotent.
_NATURAL_KEY = ["classification_code", "cmd_code", "reporter_code", "partner_code", "flow_code", "period"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def _connection(conn: Any = None) -> Iterator[Any]:
    """Use a caller-supplied connection (tests) or a pooled one."""
    if conn is not None:
        yield conn
    else:
        with db.connect() as pooled:
            yield pooled


def row_to_dict(row: dict[str, Any]) -> dict[str, Any]:
    """Convert a DB row into a JSON-safe dict (Decimal -> float, tz -> ISO)."""
    out: dict[str, Any] = {}
    for key, value in row.items():
        if key in _NUMERIC_COLUMNS:
            out[key] = float(value) if value is not None else None
        elif isinstance(value, datetime):
            out[key] = value.isoformat()
        else:
            out[key] = value
    return out


# --- write path -------------------------------------------------------------


def upsert_trades(rows: list[dict[str, Any]], *, conn: Any = None) -> int:
    """Insert or update normalised trade rows on the natural key.

    Returns the number of rows written. Safe to call repeatedly: an identical
    Comtrade record updates its existing row instead of inserting a duplicate.
    """
    if not rows:
        return 0
    placeholders = ", ".join(["%s"] * len(_INSERT_COLUMNS))
    columns = ", ".join(_INSERT_COLUMNS)
    conflict_update = ", ".join(
        f"{col} = EXCLUDED.{col}" for col in _INSERT_COLUMNS if col not in _NATURAL_KEY and col != "id"
    )
    sql = (
        f"INSERT INTO comtrade_trades ({columns}) VALUES ({placeholders}) "
        f"ON CONFLICT ON CONSTRAINT comtrade_trades_natural_key DO UPDATE SET "
        f"{conflict_update}, updated_at = now()"
    )
    with _connection(conn) as c:
        for row in rows:
            values = [row.get(col) for col in _INSERT_COLUMNS]
            c.execute(sql, tuple(values))
    return len(rows)


def fetch_and_store(
    *,
    hs_code: str,
    reporter_code: str,
    partner_code: str,
    flow_code: str,
    freq_code: str,
    periods: list[str],
    classification: str = "HS",
    max_records: int | None = None,
    bust_cache: bool = False,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Pull one slice from UN Comtrade, normalise it, and upsert into Postgres.

    ``periods`` is the explicit list to fetch (already validated/capped by the
    router). Returns a summary; raises comtrade.ComtradeError on upstream
    failure (already logged without credentials).
    """
    written = 0
    fetched_records = 0
    period_csv = ",".join(periods)
    clean_hs = re.sub(r"\D", "", hs_code or "")
    target_cmd = hs_code
    try:
        payload = comtrade.fetch_final_data(
            period=period_csv,
            reporter_code=reporter_code,
            cmd_code=target_cmd,
            flow_code=flow_code,
            partner_code=partner_code or None,
            classification=classification,
            freq_code=freq_code,
            max_records=max_records,
            bust_cache=bust_cache,
        )
    except comtrade.ComtradeError as err:
        if len(clean_hs) >= 7 and err.status == 400:
            target_cmd = clean_hs[:6]
            payload = comtrade.fetch_final_data(
                period=period_csv,
                reporter_code=reporter_code,
                cmd_code=target_cmd,
                flow_code=flow_code,
                partner_code=partner_code or None,
                classification=classification,
                freq_code=freq_code,
                max_records=max_records,
                bust_cache=bust_cache,
            )
        else:
            raise
    raw_rows = payload.get("data") or []
    if not raw_rows and len(clean_hs) >= 7 and target_cmd != clean_hs[:6]:
        try:
            sub_payload = comtrade.fetch_final_data(
                period=period_csv,
                reporter_code=reporter_code,
                cmd_code=clean_hs[:6],
                flow_code=flow_code,
                partner_code=partner_code or None,
                classification=classification,
                freq_code=freq_code,
                max_records=max_records,
                bust_cache=bust_cache,
            )
            sub_rows = sub_payload.get("data") or []
            if sub_rows:
                raw_rows = sub_rows
                payload = sub_payload
        except comtrade.ComtradeError:
            pass
    fetched_records = len(raw_rows)
    normalised = [comtrade.normalize_record(r) for r in raw_rows if isinstance(r, dict)]
    normalised = [r for r in normalised if r.get("cmd_code") and r.get("period")]
    if normalised:
        written = upsert_trades(normalised)
    _record_sync_state(
        reporter_code=reporter_code,
        partner_code=partner_code,
        flow_code=flow_code,
        freq_code=freq_code,
        classification=classification,
        periods=periods,
        count=written,
        user_id=user_id,
    )
    return {
        "fetched": fetched_records,
        "written": written,
        "periods": periods,
        "upstream_count": payload.get("count"),
    }


def fetch_and_store_global(
    *,
    hs_code: str,
    reporter_codes: list[str],
    partner_code: str,
    flow_code: str,
    freq_code: str,
    periods: list[str],
    classification: str = "HS",
    bust_cache: bool = False,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Pull one slice for MANY reporter countries — the global price list.

    Comtrade accepts a comma-separated reporter list, so the countries are
    fetched in chunks sized from ``COMTRADE_MAX_RECORDS`` (one call per chunk,
    not one call per country). Each returned record is upserted on the natural
    key, so re-running the sync refreshes rows and never duplicates them, and
    every country that actually reported data gets its own sync-state row.
    """
    codes = comtrade.validate_reporter_codes(reporter_codes)
    periods = [p for p in (periods or []) if p]
    if not periods:
        raise comtrade.ComtradeError(400, "No periods to sync", "invalid_request")
    # How many reporters fit in one request: records ~= reporters x periods.
    per_call = max(1, config.COMTRADE_MAX_RECORDS // max(1, len(periods)))
    chunks = [codes[i : i + per_call] for i in range(0, len(codes), per_call)]

    written = 0
    fetched_records = 0
    upstream_total = 0
    reporters_seen: set[str] = set()
    rows_per_reporter: dict[str, int] = {}
    period_csv = ",".join(periods)
    clean_hs = re.sub(r"\D", "", hs_code or "")
    target_cmd = hs_code
    for chunk in chunks:
        try:
            payload = comtrade.fetch_final_data(
                period=period_csv,
                reporter_code=",".join(chunk),
                cmd_code=target_cmd,
                flow_code=flow_code,
                partner_code=partner_code or None,
                classification=classification,
                freq_code=freq_code,
                max_records=len(chunk) * len(periods),
                bust_cache=bust_cache,
            )
        except comtrade.ComtradeError as err:
            if len(clean_hs) == 8 and err.status == 400 and target_cmd != clean_hs[:6]:
                target_cmd = clean_hs[:6]
                payload = comtrade.fetch_final_data(
                    period=period_csv,
                    reporter_code=",".join(chunk),
                    cmd_code=target_cmd,
                    flow_code=flow_code,
                    partner_code=partner_code or None,
                    classification=classification,
                    freq_code=freq_code,
                    max_records=len(chunk) * len(periods),
                    bust_cache=bust_cache,
                )
            else:
                raise
        raw_rows = payload.get("data") or []
        if not raw_rows and len(clean_hs) >= 7 and target_cmd != clean_hs[:6]:
            try:
                sub_payload = comtrade.fetch_final_data(
                    period=period_csv,
                    reporter_code=",".join(chunk),
                    cmd_code=clean_hs[:6],
                    flow_code=flow_code,
                    partner_code=partner_code or None,
                    classification=classification,
                    freq_code=freq_code,
                    max_records=len(chunk) * len(periods),
                    bust_cache=bust_cache,
                )
                sub_rows = sub_payload.get("data") or []
                if sub_rows:
                    raw_rows = sub_rows
                    target_cmd = clean_hs[:6]
            except comtrade.ComtradeError:
                pass
        fetched_records += len(raw_rows)
        upstream_total += payload.get("count") or 0
        rows = [comtrade.normalize_record(r) for r in raw_rows if isinstance(r, dict)]
        rows = [r for r in rows if r.get("cmd_code") and r.get("period")]
        if rows:
            written += upsert_trades(rows)
            for row in rows:
                reporter = row.get("reporter_code")
                if not reporter:
                    continue
                reporters_seen.add(reporter)
                rows_per_reporter[reporter] = rows_per_reporter.get(reporter, 0) + 1

    # One sync-state row per country that reported, with that country's own
    # record count, so freshness and volume are per country.
    for reporter in sorted(reporters_seen):
        _record_sync_state(
            reporter_code=reporter,
            partner_code=partner_code,
            flow_code=flow_code,
            freq_code=freq_code,
            classification=classification,
            periods=periods,
            count=rows_per_reporter.get(reporter, 0),
            user_id=user_id,
        )
    return {
        "fetched": fetched_records,
        "written": written,
        "periods": periods,
        "upstream_count": upstream_total,
        "reporters_requested": len(codes),
        "reporters_synced": len(reporters_seen),
        "requests": len(chunks),
    }


def _record_sync_state(
    *,
    reporter_code: str,
    partner_code: str,
    flow_code: str,
    freq_code: str,
    classification: str,
    periods: list[str],
    count: int,
    user_id: str | None,
) -> None:
    slice_key = f"{classification}:{reporter_code}:{partner_code}:{flow_code}:{freq_code}"
    last_period = max(periods) if periods else None
    sql = (
        "INSERT INTO comtrade_sync_state "
        "(slice_key, reporter_code, partner_code, flow_code, freq_code, classification_code, "
        " last_period, last_synced_at, last_synced_by, record_count, last_error) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL) "
        "ON CONFLICT (slice_key) DO UPDATE SET "
        " last_period = EXCLUDED.last_period, last_synced_at = EXCLUDED.last_synced_at, "
        " last_synced_by = EXCLUDED.last_synced_by, "
        " record_count = comtrade_sync_state.record_count + EXCLUDED.record_count, "
        " last_error = NULL"
    )
    with db.connect() as conn:
        conn.execute(
            sql,
            (
                slice_key,
                reporter_code,
                partner_code or "0",
                flow_code,
                freq_code,
                classification,
                last_period,
                _now(),
                user_id or "system",
                count,
            ),
        )


def record_sync_error(
    *,
    reporter_code: str,
    partner_code: str,
    flow_code: str,
    freq_code: str,
    classification: str,
    message: str,
) -> None:
    """Persist a sync failure (without credentials) so the UI can surface it."""
    slice_key = f"{classification}:{reporter_code}:{partner_code}:{flow_code}:{freq_code}"
    sql = (
        "INSERT INTO comtrade_sync_state "
        "(slice_key, reporter_code, partner_code, flow_code, freq_code, classification_code, last_error) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (slice_key) DO UPDATE SET last_error = EXCLUDED.last_error"
    )
    with db.connect() as conn:
        conn.execute(
            sql,
            (slice_key, reporter_code, partner_code or "0", flow_code, freq_code, classification, message[:500]),
        )


# --- read path -------------------------------------------------------------


def _build_filters(
    *,
    hs_code: str | None,
    reporter_code: str | None,
    partner_code: str | None,
    flow_code: str | None,
    period_from: str | None,
    period_to: str | None,
    search: str | None,
    freq_code: str | None = None,
) -> tuple[str, list[Any]]:
    where: list[str] = []
    params: list[Any] = []
    if freq_code:
        # Annual (YYYY) and monthly (YYYYMM) periods coexist in the table;
        # without this the two frequencies would interleave in one series.
        where.append("freq_code = %s")
        params.append(freq_code)
    if hs_code:
        # Prefix match so "2915" matches 291533 etc.; exact TOTAL stays exact.
        # If an 8-digit HSN code is given, also match its 6-digit HS subheading
        clean = comtrade.clean_hs_code(hs_code)
        digits = re.sub(r"\D", "", clean)
        if len(digits) >= 8:
            where.append("(cmd_code = %s OR cmd_code LIKE %s OR cmd_code = %s OR cmd_code = %s)")
            params.extend([clean, f"{clean}%", digits[:6], digits[:4]])
        elif len(digits) == 6:
            where.append("(cmd_code = %s OR cmd_code LIKE %s OR cmd_code = %s)")
            params.extend([clean, f"{clean}%", digits[:4]])
        else:
            where.append("(cmd_code = %s OR cmd_code LIKE %s)")
            params.extend([clean, f"{clean}%"])
    if reporter_code:
        where.append("reporter_code = %s")
        params.append(reporter_code)
    if partner_code:
        where.append("partner_code = %s")
        params.append(partner_code)
    if flow_code:
        where.append("flow_code = %s")
        params.append(flow_code)
    if period_from:
        where.append("period >= %s")
        params.append(period_from)
    if period_to:
        where.append("period <= %s")
        params.append(period_to)
    if search:
        where.append("(cmd_desc ILIKE %s OR reporter_name ILIKE %s OR partner_name ILIKE %s)")
        like = f"%{search}%"
        params.extend([like, like, like])
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    return clause, params


def query_trades(
    *,
    hs_code: str | None = None,
    reporter_code: str | None = None,
    partner_code: str | None = None,
    flow_code: str | None = None,
    period_from: str | None = None,
    period_to: str | None = None,
    search: str | None = None,
    freq_code: str | None = None,
    limit: int = 100,
    offset: int = 0,
    conn: Any = None,
) -> dict[str, Any]:
    """Filtered, paginated trade rows plus total count and aggregates."""
    limit = max(1, min(limit, 1000))
    offset = max(0, offset)
    clause, params = _build_filters(
        hs_code=hs_code,
        reporter_code=reporter_code,
        partner_code=partner_code,
        flow_code=flow_code,
        period_from=period_from,
        period_to=period_to,
        search=search,
        freq_code=freq_code,
    )
    # The "Country price list" spans EVERY reporting country for the slice:
    # the reporter filter scopes the records, KPIs and origins table, but the
    # global comparison must not collapse to the one selected reporter.
    all_clause, all_params = _build_filters(
        hs_code=hs_code,
        reporter_code=None,
        partner_code=partner_code,
        flow_code=flow_code,
        period_from=period_from,
        period_to=period_to,
        search=search,
        freq_code=freq_code,
    )
    with _connection(conn) as c:
        total = c.execute(f"SELECT count(*) AS n FROM comtrade_trades{clause}", tuple(params)).fetchone()["n"]
        rows = c.execute(
            f"SELECT {_SELECT_COLUMNS} FROM comtrade_trades{clause} "
            f"ORDER BY period DESC, updated_at DESC LIMIT %s OFFSET %s",
            (*params, limit, offset),
        ).fetchall()
        agg = c.execute(
            "SELECT count(*) AS rows, sum(trade_value_usd) AS trade_value_usd, "
            " sum(qty) AS qty, sum(net_wgt_kg) AS net_wgt_kg, "
            " count(unit_value_usd_per_t) AS unit_value_rows, "
            " min(period) AS min_period, max(period) AS max_period "
            f"FROM comtrade_trades{clause}",
            tuple(params),
        ).fetchone()
        # Per-origin totals over the WHOLE filtered slice (not the current page)
        # — the "Origins compared" table and the price-by-origin chart need
        # volume/price/range per partner even when more rows exist than `limit`.
        by_origin_rows = c.execute(
            "SELECT partner_code, partner_name, count(*) AS records, "
            " count(DISTINCT period) AS periods, "
            " sum(trade_value_usd) AS trade_value_usd, sum(net_wgt_kg) AS net_wgt_kg, "
            " count(unit_value_usd_per_t) AS unit_value_rows, "
            " min(unit_value_usd_per_t) AS min_unit_value, "
            " max(unit_value_usd_per_t) AS max_unit_value "
            f"FROM comtrade_trades{clause} "
            "GROUP BY partner_code, partner_name ORDER BY sum(net_wgt_kg) DESC NULLS LAST",
            tuple(params),
        ).fetchall()
        # The same aggregates per REPORTING country: the "global price list"
        # the tab shows once several countries have been synced for a slice.
        # Deliberately over `all_clause` (no reporter filter) — see above.
        by_reporter_rows = c.execute(
            "SELECT reporter_code, reporter_name, count(*) AS records, "
            " count(DISTINCT period) AS periods, "
            " sum(trade_value_usd) AS trade_value_usd, sum(net_wgt_kg) AS net_wgt_kg, "
            " count(unit_value_usd_per_t) AS unit_value_rows, "
            " min(unit_value_usd_per_t) AS min_unit_value, "
            " max(unit_value_usd_per_t) AS max_unit_value "
            f"FROM comtrade_trades{all_clause} "
            "GROUP BY reporter_code, reporter_name ORDER BY sum(net_wgt_kg) DESC NULLS LAST",
            tuple(all_params),
        ).fetchall()

    trade_value = float(agg["trade_value_usd"]) if agg["trade_value_usd"] is not None else None
    net_wgt = float(agg["net_wgt_kg"]) if agg["net_wgt_kg"] is not None else None
    # Aggregate unit value = total value / total net weight; only when the
    # weights are present and positive (comparable units).
    agg_unit_value = round(trade_value / net_wgt * 1000, 2) if trade_value and net_wgt and net_wgt > 0 else None
    return {
        "rows": [row_to_dict(r) for r in rows],
        "total": int(total),
        "limit": limit,
        "offset": offset,
        "by_origin": [_group_total(r, "partner_code", "partner_name") for r in by_origin_rows],
        "by_reporter": [_group_total(r, "reporter_code", "reporter_name") for r in by_reporter_rows],
        "summary": {
            "rows": int(agg["rows"]),
            "trade_value_usd": trade_value,
            "qty": float(agg["qty"]) if agg["qty"] is not None else None,
            "net_wgt_kg": net_wgt,
            "unit_value_usd_per_t": agg_unit_value,
            "unit_value_rows": int(agg["unit_value_rows"] or 0),
            "min_period": agg["min_period"],
            "max_period": agg["max_period"],
        },
    }


def _group_total(row: dict[str, Any], code_key: str, name_key: str) -> dict[str, Any]:
    """Shape one GROUP BY row (partner or reporter) for the API.

    The unit value of a group is group value ÷ group net weight — the same
    rule as the record-level one, applied to the totals.
    """
    trade_value = row["trade_value_usd"]
    net_wgt = row["net_wgt_kg"]
    return {
        code_key: row[code_key],
        name_key: row[name_key],
        "records": int(row["records"] or 0),
        "periods": int(row["periods"] or 0),
        "trade_value_usd": float(trade_value) if trade_value is not None else None,
        "net_wgt_kg": float(net_wgt) if net_wgt is not None else None,
        "unit_value_rows": int(row["unit_value_rows"] or 0),
        "unit_value_usd_per_t": (
            round(float(trade_value) / float(net_wgt) * 1000, 2)
            if trade_value and net_wgt and float(net_wgt) > 0
            else None
        ),
        "min_unit_value": float(row["min_unit_value"]) if row["min_unit_value"] is not None else None,
        "max_unit_value": float(row["max_unit_value"]) if row["max_unit_value"] is not None else None,
    }


def query_trend(
    *,
    hs_code: str,
    reporter_code: str | None = None,
    partner_code: str | None = None,
    flow_code: str | None = None,
    period_from: str | None = None,
    period_to: str | None = None,
    freq_code: str | None = None,
    conn: Any = None,
) -> list[dict[str, Any]]:
    """Per-period aggregates for one HS code: value, qty and unit value."""
    clean = comtrade.clean_hs_code(hs_code)
    digits = re.sub(r"\D", "", clean)
    if len(digits) >= 8:
        where = ["(cmd_code = %s OR cmd_code = %s OR cmd_code = %s)"]
        params: list[Any] = [clean, digits[:6], digits[:4]]
    elif len(digits) == 6:
        where = ["(cmd_code = %s OR cmd_code LIKE %s)"]
        params: list[Any] = [clean, f"{clean}%"]
    else:
        where = ["(cmd_code = %s OR cmd_code LIKE %s)"]
        params: list[Any] = [clean, f"{clean}%"]
    if freq_code:
        where.append("freq_code = %s")
        params.append(freq_code)
    if reporter_code:
        where.append("reporter_code = %s")
        params.append(reporter_code)
    if partner_code:
        where.append("partner_code = %s")
        params.append(partner_code)
    if flow_code:
        where.append("flow_code = %s")
        params.append(flow_code)
    if period_from:
        where.append("period >= %s")
        params.append(period_from)
    if period_to:
        where.append("period <= %s")
        params.append(period_to)
    clause = " WHERE " + " AND ".join(where)
    with _connection(conn) as c:
        rows = c.execute(
            "SELECT period, sum(trade_value_usd) AS trade_value_usd, sum(qty) AS qty, "
            " sum(net_wgt_kg) AS net_wgt_kg, count(*) AS records "
            f"FROM comtrade_trades{clause} GROUP BY period ORDER BY period ASC",
            tuple(params),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        value = float(r["trade_value_usd"]) if r["trade_value_usd"] is not None else None
        weight = float(r["net_wgt_kg"]) if r["net_wgt_kg"] is not None else None
        unit_value, basis = comtrade.compute_unit_value(value, weight)
        out.append(
            {
                "period": r["period"],
                "trade_value_usd": value,
                "qty": float(r["qty"]) if r["qty"] is not None else None,
                "net_wgt_kg": weight,
                "records": int(r["records"]),
                "unit_value_usd_per_t": unit_value,
                "unit_value_basis": basis,
            }
        )
    return out


def sync_state(
    *, reporter_code: str | None = None, partner_code: str | None = None,
    flow_code: str | None = None, freq_code: str | None = None, conn: Any = None,
) -> list[dict[str, Any]]:
    """Sync bookkeeping rows for the requested slice (all slices when empty)."""
    where: list[str] = []
    params: list[Any] = []
    for col, val in (
        ("reporter_code", reporter_code),
        ("partner_code", partner_code),
        ("flow_code", flow_code),
        ("freq_code", freq_code),
    ):
        if val:
            where.append(f"{col} = %s")
            params.append(val)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with _connection(conn) as c:
        rows = c.execute(
            f"SELECT * FROM comtrade_sync_state{clause} ORDER BY last_synced_at DESC NULLS LAST",
            tuple(params),
        ).fetchall()
    return [row_to_dict(r) for r in rows]


def reference_countries(conn: Any = None) -> list[dict[str, Any]]:
    """Distinct reporter/partner countries already present in local data.

    Lets the UI offer a country filter without another upstream call.
    """
    with _connection(conn) as c:
        reporters = c.execute(
            "SELECT DISTINCT reporter_code AS code, reporter_name AS name "
            "FROM comtrade_trades WHERE reporter_code <> '' ORDER BY reporter_name"
        ).fetchall()
        partners = c.execute(
            "SELECT DISTINCT partner_code AS code, partner_name AS name "
            "FROM comtrade_trades WHERE partner_code <> '' AND partner_code <> '0' ORDER BY partner_name"
        ).fetchall()
    seen: dict[str, dict[str, Any]] = {}
    for r in list(reporters) + list(partners):
        code = str(r["code"])
        if code and code not in seen:
            seen[code] = {"code": code, "name": r["name"] or code}
    return sorted(seen.values(), key=lambda c: c["name"] or "")


# --- official country reference --------------------------------------------

# The official reporter list changes rarely; refresh it at most weekly so the
# country selector does not download ~250 KB on every restart.
REFERENCE_MAX_AGE = timedelta(days=7)
_reference_lock = threading.Lock()


def upsert_reference_countries(rows: list[dict[str, Any]], *, conn: Any = None) -> int:
    """Cache the official reporter reference; safe to call repeatedly."""
    if not rows:
        return 0
    sql = (
        "INSERT INTO comtrade_reference_countries (code, name, iso2, iso3, is_group, fetched_at) "
        "VALUES (%s, %s, %s, %s, %s, now()) "
        "ON CONFLICT (code) DO UPDATE SET "
        "name = EXCLUDED.name, iso2 = EXCLUDED.iso2, iso3 = EXCLUDED.iso3, "
        "is_group = EXCLUDED.is_group, fetched_at = now()"
    )
    with _connection(conn) as c:
        for row in rows:
            c.execute(sql, (row["code"], row["name"], row.get("iso2"), row.get("iso3"), row.get("is_group") or 0))
    return len(rows)


def _stored_reference(conn: Any = None) -> tuple[list[dict[str, Any]], datetime | None]:
    """Cached reference rows plus the newest ``fetched_at`` (or ``None``)."""
    with _connection(conn) as c:
        rows = c.execute(
            "SELECT code, name, iso2, iso3, is_group, fetched_at "
            "FROM comtrade_reference_countries ORDER BY name"
        ).fetchall()
        newest = c.execute("SELECT max(fetched_at) AS m FROM comtrade_reference_countries").fetchone()
    countries = [
        {
            "code": str(r["code"]),
            "name": r["name"],
            "iso2": r["iso2"],
            "iso3": r["iso3"],
            "is_group": bool(r["is_group"]),
        }
        for r in rows
    ]
    fetched_at = newest["m"] if newest else None
    return countries, (fetched_at if isinstance(fetched_at, datetime) else None)


def official_reference_countries(
    *, force: bool = False, conn: Any = None
) -> dict[str, Any] | None:
    """The official UN Comtrade reporter list for the country selector.

    Preference order:
    1. Fresh cached rows (no upstream call at all).
    2. Download the public ``Reporters.json`` and cache it.
    3. Stale cached rows, when the upstream file is unreachable.
    4. ``None`` — the caller then falls back to countries derived from the
       trade rows already stored locally (existing behaviour).

    The download needs no API key, so it never spends subscription quota.
    Returns ``{"countries", "source", "fetched_at"}`` or ``None``.
    """
    with _reference_lock:
        stored, fetched_at = _stored_reference(conn)
        fresh = (
            not force
            and stored
            and fetched_at is not None
            and (_now() - fetched_at) < REFERENCE_MAX_AGE
        )
        if fresh:
            return {
                "countries": stored,
                "source": "UN Comtrade reporter reference (cached)",
                "fetched_at": fetched_at.isoformat(),
            }
        try:
            downloaded = comtrade.fetch_reference_countries()
        except Exception:  # upstream unreachable or malformed; fall back to cache
            if stored:
                return {
                    "countries": stored,
                    "source": "UN Comtrade reporter reference (cached, refresh failed)",
                    "fetched_at": fetched_at.isoformat() if fetched_at else None,
                }
            return None
        if downloaded:
            upsert_reference_countries(downloaded, conn=conn)
            stored, fetched_at = _stored_reference(conn)
        if not stored:
            return None
        return {
            "countries": stored,
            "source": "UN Comtrade reporter reference",
            "fetched_at": fetched_at.isoformat() if fetched_at else None,
        }
