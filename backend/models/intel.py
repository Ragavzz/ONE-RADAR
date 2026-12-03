"""Intel collection — Market intelligence notes: competitors, end uses and benchmarks with sources.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Intel(CollectionPolicy):
    name = "intel"
