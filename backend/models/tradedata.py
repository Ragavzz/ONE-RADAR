"""TradeData collection — Imported shipment datasets used by the market finder and price comparison.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class TradeData(CollectionPolicy):
    name = "tradedata"
