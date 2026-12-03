"""OrgUnits collection — Divisions and departments in the organisation.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class OrgUnits(CollectionPolicy):
    name = "orgunits"
    write_roles = frozenset({"Admin"})
    gate_name = "Admin"

