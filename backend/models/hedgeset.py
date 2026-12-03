from .base import CollectionPolicy


class HedgeSet(CollectionPolicy):
    name = "hedgeset"
    read_roles = frozenset({"Admin", "Finance"})
    write_roles = frozenset({"Admin", "Finance"})
    gate_name = "Finance"

