"""Contacts collection — Business contacts for buyers, prospects, and vendors.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Contacts(CollectionPolicy):
    name = "contacts"

