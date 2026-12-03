"""Experiments collection — Curve-fitting lab datasets for chemical property models.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Experiments(CollectionPolicy):
    name = "experiments"
