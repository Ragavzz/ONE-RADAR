"""Assets collection — Fixed asset register with depreciation schedule (Finance role).

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Assets(CollectionPolicy):
    name = "assets"
    # Finance-role data: visible and writable by Admin and Finance only.
    read_roles = frozenset({"Admin", "Finance"})
    write_roles = frozenset({"Admin", "Finance"})
    gate_name = "Finance"