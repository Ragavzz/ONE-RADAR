"""Orders collection — Trade deal file records behind the Trade Desk: enquiry, quote, contract, shipment and settlement stages.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Orders(CollectionPolicy):
    name = "orders"
