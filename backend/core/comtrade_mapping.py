"""Map normalized UN Comtrade trade rows into the buyer's Excel column layout.

Pure functions with no I/O so the mapping can be unit-tested in isolation.

Business definitions
--------------------
UN Comtrade is a **country-level trade statistics** source: a record says
"reporter R reported flow F with partner P for period T and commodity HS h".
It never names companies.

* ``COUNTRY OF ORIGIN`` — where the goods are deemed to come from:
  - Imports (``M``) / Re-imports (``I``): the goods enter the reporter FROM the
    partner, so the origin is the **partner**.
  - Exports (``X``) / Re-exports (``R``): the goods leave the reporter TO the
    partner, so from the partner's perspective the origin is the **reporter**.
* ``PURCHASING COUNTRY`` — the country buying (import) or the destination
  country (export):
  - Imports / Re-imports: the **reporter** (it is the buyer of record).
  - Exports / Re-exports: the **partner** (the destination market).
* ``SUPPLIER`` / ``PURCHASER`` — **always empty**: Comtrade carries no company
  names and none is fabricated here.

``UNIT PRICE`` is an *average trade unit value* (trade value ÷ net weight), not
a live market price or a supplier quotation.
"""
from __future__ import annotations

from typing import Any, Iterable

# The exact column order of the buyer's Excel worksheet.
EXCEL_COLUMNS: list[str] = [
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

# Human-readable label for the flow code of each record (kept in sync with the
# row's own flow_desc when present).
FLOW_LABELS: dict[str, str] = {
    "M": "Imports",
    "X": "Exports",
    "R": "Re-exports",
    "I": "Re-imports",
}

IMPORT_FLOWS = frozenset({"M", "I"})
EXPORT_FLOWS = frozenset({"X", "R"})

DATA_SOURCE_LABEL = "UN Comtrade"

# Shown with every export so the number is never mistaken for a spot price.
UNIT_PRICE_NOTE = (
    "UNIT PRICE is an average trade unit value = trade value (USD) / net weight "
    "(KG) x 1000, computed by One Radar from UN Comtrade totals. It is not a "
    "live market price, a supplier quotation, or a China domestic price."
)


def direction(flow_code: str | None) -> str:
    """Classify a flow code as ``"import"``, ``"export"`` or ``"other"``."""
    code = (flow_code or "").strip().upper()
    if code in IMPORT_FLOWS:
        return "import"
    if code in EXPORT_FLOWS:
        return "export"
    return "other"


def origin_and_purchasing(flow_code: str | None, reporter: str, partner: str) -> tuple[str, str]:
    """Return ``(country_of_origin, purchasing_country)`` for a trade flow.

    ``reporter`` / ``partner`` are the display names. Falls back to the
    "other" direction (origin = partner, purchasing = reporter) so an unknown
    flow is never silently flipped the wrong way.
    """
    if direction(flow_code) == "export":
        return reporter, partner
    return partner, reporter


def _text(value: Any) -> str | None:
    """Trim to a string, mapping empty / placeholder values to ``None``."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"n/a", "na", "none", "null", "-"}:
        return None
    return text


def _number(value: Any) -> float | None:
    """Coerce to float; ``None`` when missing or not numeric."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def compute_unit_price(trade_value_usd: Any, net_wgt_kg: Any) -> float | None:
    """USD per metric tonne, or ``None`` when either input is unusable.

    Same rule as :func:`core.comtrade.compute_unit_value`: value and weight must
    both be present and strictly positive, and the result is rounded to two
    decimals so the export shows exactly the stored ``unit_value_usd_per_t``.
    """
    value = _number(trade_value_usd)
    weight = _number(net_wgt_kg)
    if value is None or weight is None or value <= 0 or weight <= 0:
        return None
    return round(value / weight * 1000.0, 2)


def map_trade_row_to_excel(row: dict[str, Any]) -> dict[str, Any]:
    """Map one normalized Comtrade row onto the Excel columns.

    Only values present in the record are written; unavailable fields (SITC,
    company names, missing weights) stay ``None`` rather than being invented.
    """
    reporter_name = _text(row.get("reporter_name")) or _text(row.get("reporter_code")) or ""
    partner_name = _text(row.get("partner_name")) or _text(row.get("partner_code")) or ""
    flow_code = _text(row.get("flow_code"))
    origin, purchasing = origin_and_purchasing(flow_code, reporter_name, partner_name)

    classification = (_text(row.get("classification_code")) or "").upper()
    # Comtrade returns one classification per request: the cmd_code is a SITC
    # code only when the request itself asked for SITC. There is no HS->SITC
    # mapping in this project, so the column stays empty otherwise.
    sitc = _text(row.get("cmd_code")) if classification == "SITC" else None

    return {
        "DATA SOURCE": DATA_SOURCE_LABEL,
        "DATE": _text(row.get("period")),
        "HS CODE": _text(row.get("cmd_code")),
        "SITC": sitc,
        "PRODUCT DESCRIPTION": _text(row.get("cmd_desc")),
        # Comtrade is country-level: no company names, so these stay empty.
        "SUPPLIER": None,
        "PURCHASER": None,
        "COUNTRY OF ORIGIN": origin or None,
        "PURCHASING COUNTRY": purchasing or None,
        "TOTAL VALUE": _number(row.get("trade_value_usd")),
        "UNIT PRICE": compute_unit_price(row.get("trade_value_usd"), row.get("net_wgt_kg")),
        "WEIGHT (KG)": _number(row.get("net_wgt_kg")),
        # Extra audit context kept alongside the columns (never exported to the
        # sheet, but useful in the UI and in API responses).
        "flow_code": flow_code,
        "flow_label": FLOW_LABELS.get((flow_code or "").upper(), _text(row.get("flow_desc"))),
        "reporter_code": _text(row.get("reporter_code")),
        "partner_code": _text(row.get("partner_code")),
        "comtrade_id": row.get("id"),
    }


def map_trades_to_excel(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Map a batch of Comtrade rows to their Excel column dictionaries."""
    return [map_trade_row_to_excel(row) for row in rows]
