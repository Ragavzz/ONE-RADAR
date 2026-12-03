"""ChemLib collection — Chemical library: catalogue, decoded reference chemicals and Somu records.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class ChemLib(CollectionPolicy):
    name = "chemlib"
