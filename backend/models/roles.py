"""Roles collection — Custom role definitions and permissions.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Roles(CollectionPolicy):
    name = "roles"
    write_roles = frozenset({"Admin"})
    gate_name = "Admin"

