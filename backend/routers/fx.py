"""Authenticated spot FX lookup used to update the workspace reference rate."""

import json
import math
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException, Request as FastAPIRequest

import config
from core import security

router = APIRouter(prefix="/api/fx")
_CACHE_TTL_SECONDS = 3600
_cached_rate: dict | None = None
_cached_at = 0.0


@router.get("/latest")
def latest_usd_inr(request: FastAPIRequest) -> dict:
    """Return USD→INR from ExchangeRate-API without exposing its key."""
    security.user_from_request(request)
    rate = None
    updated_at = None
    source = "ExchangeRate-API"

    if config.EXCHANGE_RATE_API_KEY:
        url = (
            "https://v6.exchangerate-api.com/v6/"
            f"{config.EXCHANGE_RATE_API_KEY}/latest/USD"
        )
        try:
            req = Request(url, headers={"Accept": "application/json"})
            with urlopen(req, timeout=8) as response:
                payload = json.loads(response.read())
                if payload.get("result") == "success":
                    raw = (payload.get("conversion_rates") or {}).get("INR")
                    if raw is not None and math.isfinite(float(raw)) and float(raw) > 0:
                        rate = float(raw)
                        updated_at = payload.get("time_last_update_utc")
        except Exception:
            pass

    # Fallback to open exchange rate API
    if rate is None:
        try:
            req = Request("https://open.er-api.com/v6/latest/USD", headers={"Accept": "application/json"})
            with urlopen(req, timeout=8) as response:
                payload = json.loads(response.read())
                if payload.get("result") == "success":
                    raw = (payload.get("rates") or {}).get("INR")
                    if raw is not None and math.isfinite(float(raw)) and float(raw) > 0:
                        rate = float(raw)
                        updated_at = payload.get("time_last_update_utc")
                        source = "Open Exchange Rates (live)"
        except Exception:
            pass

    # Final static fallback
    if rate is None:
        rate = 86.5
        source = "Reference Baseline"

    _cached_rate = {
        "base": "USD",
        "target": "INR",
        "rate": rate,
        "updated_at": updated_at,
        "source": source,
    }
    _cached_at = time.monotonic()
    return _cached_rate
