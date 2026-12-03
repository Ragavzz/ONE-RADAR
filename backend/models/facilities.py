"""Facilities collection — Credit facilities: PCFC, packing credit and their limits (Finance role).

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Facilities(CollectionPolicy):
    name = "facilities"
    # Finance-role data: visible and writable by Admin and Finance only.
    read_roles = frozenset({"Admin", "Finance"})
    write_roles = frozenset({"Admin", "Finance"})
    gate_name = "Finance"