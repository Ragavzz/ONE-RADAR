"""Finder → supplier directory lookups.

Endpoints (under the app's /api prefix, session-cookie auth like every other
router; the directory key never leaves the backend):

  GET /api/finder/suppliers   suppliers matching an HS code or a company name

Results are directory data, not a verified audit, a supplier recommendation
or a live quotation. The response carries that note plus an attribution so
the UI can show it next to the table.
"""

from typing import Literal
import re

from fastapi import APIRouter, HTTPException, Query, Request

import config
from core import reevol, security

router = APIRouter(prefix="/api/finder")

SOURCE_NOTE = {
    "source": reevol.SOURCE_NAME,
    "source_url": reevol.SOURCE_URL,
    "kind": "supplier_directory",
    "note": reevol.SUPPLIER_NOTE,
}


def _lookup_price(conn, card: dict, hs_code: str | None, heading: str | None, query: str) -> tuple[float | None, str | None]:
    country = (card.get("hqCountry") or "").strip()
    hs_candidates: list[str] = []
    if hs_code:
        clean_hs = re.sub(r"\D", "", hs_code)
        if len(clean_hs) >= 6:
            hs_candidates.append(clean_hs[:6])
        if len(clean_hs) >= 4 and clean_hs[:4] not in hs_candidates:
            hs_candidates.append(clean_hs[:4])
    for h in card.get("hsCodes") or []:
        ch = re.sub(r"\D", "", str(h))
        if len(ch) >= 4 and ch not in hs_candidates:
            hs_candidates.append(ch)
    if heading and heading not in hs_candidates:
        hs_candidates.append(heading)

    # 1. Comtrade trade records by supplier country
    for h in hs_candidates:
        if country:
            r = conn.execute(
                "SELECT unit_value_usd_per_t, partner_name FROM comtrade_trades "
                "WHERE cmd_code LIKE %s AND (partner_name ILIKE %s OR reporter_name ILIKE %s) "
                "AND unit_value_usd_per_t IS NOT NULL ORDER BY period DESC LIMIT 1",
                (f"{h}%", f"%{country}%", f"%{country}%"),
            ).fetchone()
            if r and r["unit_value_usd_per_t"]:
                return round(float(r["unit_value_usd_per_t"]), 2), f"{country} benchmark"

    # 2. Comtrade overall for HS code
    for h in hs_candidates:
        r = conn.execute(
            "SELECT unit_value_usd_per_t FROM comtrade_trades "
            "WHERE cmd_code LIKE %s AND unit_value_usd_per_t IS NOT NULL "
            "ORDER BY period DESC LIMIT 1",
            (f"{h}%",),
        ).fetchone()
        if r and r["unit_value_usd_per_t"]:
            return round(float(r["unit_value_usd_per_t"]), 2), "UN Comtrade"

    # 3. Product in app_records catalog
    clean_q = query.strip()
    for h in hs_candidates:
        prod_row = conn.execute(
            "SELECT data FROM app_records WHERE collection = 'products' "
            "AND (data->>'hs' LIKE %s OR data->>'name' ILIKE %s) LIMIT 1",
            (f"%{h}%", f"%{clean_q or h}%"),
        ).fetchone()
        if prod_row:
            p_data = prod_row["data"]
            if country:
                mkt_row = conn.execute(
                    "SELECT data FROM app_records WHERE collection = 'markets' "
                    "AND data->>'productId' = %s AND data->>'market' ILIKE %s LIMIT 1",
                    (p_data.get("id"), f"%{country}%"),
                ).fetchone()
                if mkt_row and mkt_row["data"].get("cif"):
                    return round(float(mkt_row["data"]["cif"]), 2), "Market CIF"
            exw = p_data.get("exwKg")
            if exw and float(exw) > 0:
                return round(float(exw) * 1000 / 94.86, 2), "Plant ref"

    return None, None


def _enrich_cards_with_price(result: dict) -> None:
    hs_code = result.get("hs_code")
    heading = result.get("heading")
    query = result.get("query") or ""

    card_lists = [
        result.get("results"),
        result.get("hs6_results"),
        result.get("related_results"),
    ]
    all_cards = [c for cl in card_lists if isinstance(cl, list) for c in cl if isinstance(c, dict)]
    if not all_cards:
        return

    try:
        from core import db
        with db.connect() as conn:
            for card in all_cards:
                price, note = _lookup_price(conn, card, hs_code, heading, query)
                card["price"] = price
                card["price_usd_per_t"] = price
                card["price_note"] = note
                card["price_currency"] = "USD" if price is not None else None
                card["price_unit"] = "$/t" if price is not None else None
    except Exception:
        for card in all_cards:
            card["price"] = None
            card["price_usd_per_t"] = None
            card["price_note"] = None


def _require_auth(request: Request) -> dict:
    return security.user_from_request(request)


@router.get("/suppliers")
def finder_suppliers(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    country: str | None = Query(default=None, max_length=80),
    business_type: Literal["manufacturer", "trading_company", "any"] | None = Query(default=None),
    limit: int = Query(default=12, ge=1, le=25),
    bust_cache: bool = Query(default=False),
    include_related: bool = Query(default=False),
) -> dict:
    """Suppliers for a search box entry, routed upstream on what it looks like.

    ``include_related`` asks for the 4-digit heading results *beside* exact
    matches; without it the heading is only fetched as a fallback when the
    entered code has no exact match. Either way the two lists stay separate.
    """
    _require_auth(request)
    try:
        result = reevol.find_suppliers(
            q,
            country=country,
            business_type=business_type,
            limit=limit,
            bust_cache=bust_cache,
            include_related=include_related,
        )
    except reevol.ReevolError as error:
        # Message comes from the typed error; the key is never included.
        raise HTTPException(status_code=error.status, detail=str(error)) from None
    except Exception:
        raise HTTPException(status_code=500, detail="Could not look up suppliers") from None

    # Attach live benchmark pricing from the API
    _enrich_cards_with_price(result)

    # SOURCE_NOTE supplies the attribution; ``result`` is spread after it so a
    # mode-specific note (e.g. the HS-length guidance for mode="invalid") is
    # never clobbered by the generic supplier-directory note.
    return {**SOURCE_NOTE, **result, "key_configured": bool(config.REEVOL_API_KEY)}
