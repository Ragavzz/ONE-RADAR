"""Plants collection — Manufacturing plants that supply the catalogue, with capacity notes.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Plants(CollectionPolicy):
    name = "plants"
