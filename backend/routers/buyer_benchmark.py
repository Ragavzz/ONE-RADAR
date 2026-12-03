"""Country-level historical buyer/supplier benchmarks from UN Comtrade."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request

from core import buyer_benchmark, comtrade, security

router = APIRouter(prefix="/api/market-radar")


@router.get("/buyer-price-benchmark")
def historical_price_benchmark(
    request: Request,
    hs_code: str = Query(min_length=2, max_length=24),
    reporter_code: str = Query(min_length=1, max_length=3),
    partner_code: str = Query(min_length=1, max_length=3),
    side: Literal["buyer", "supplier"] = "buyer",
    frequency: Literal["monthly", "quarterly", "yearly"] = "yearly",
    date_from: str = Query(min_length=7, max_length=7),
    date_to: str = Query(min_length=7, max_length=7),
    bust_cache: bool = False,
) -> dict:
    security.user_from_request(request)
    try:
        return buyer_benchmark.fetch_benchmark(
            hs_code=hs_code,
            reporter_code=reporter_code,
            partner_code=partner_code,
            side=side,
            frequency=frequency,
            date_from=date_from,
            date_to=date_to,
            bust_cache=bust_cache,
        )
    except comtrade.ComtradeError as error:
        raise HTTPException(status_code=error.status, detail=str(error)) from None
    except Exception:
        raise HTTPException(status_code=500, detail="Could not retrieve the Comtrade price benchmark") from None
