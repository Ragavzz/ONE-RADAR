"""Products collection — Export catalogue entries: product identity, HS code, plant linkage and packaging.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Products(CollectionPolicy):
    name = "products"
