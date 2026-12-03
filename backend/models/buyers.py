"""Buyers collection — Customer directory: country, terms, contacts and price history.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Buyers(CollectionPolicy):
    name = "buyers"
