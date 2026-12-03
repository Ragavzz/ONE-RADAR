from .base import CollectionPolicy


class ReconDay(CollectionPolicy):
    name = "reconday"
    read_roles = frozenset({"Admin", "Finance"})
    write_roles = frozenset({"Admin", "Finance"})
    gate_name = "Finance"
