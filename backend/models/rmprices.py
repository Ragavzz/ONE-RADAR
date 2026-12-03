"""RmPrices collection — Raw-material price benchmarks feeding product costing.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class RmPrices(CollectionPolicy):
    name = "rmprices"
