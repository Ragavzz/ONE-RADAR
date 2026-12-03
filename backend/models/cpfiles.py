"""CpFiles collection — Counterparty credit and compliance underwriting files.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class CpFiles(CollectionPolicy):
    name = "cpfiles"

