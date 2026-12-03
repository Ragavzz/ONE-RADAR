"""Journals collection — Double-entry journal vouchers (manual and AI-drafted) (Finance role).

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Journals(CollectionPolicy):
    name = "journals"
    # Finance-role data: visible and writable by Admin and Finance only.
    read_roles = frozenset({"Admin", "Finance"})
    write_roles = frozenset({"Admin", "Finance"})
    gate_name = "Finance"