"""Invoices collection — Proforma, commercial and tax invoices; issued ones post to the ledger.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Invoices(CollectionPolicy):
    name = "invoices"
