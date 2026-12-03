"""Samples collection — Sample dispatch log: courier tracking, cost and buyer feedback.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Samples(CollectionPolicy):
    name = "samples"
