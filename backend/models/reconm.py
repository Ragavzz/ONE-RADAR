from .base import CollectionPolicy


class ReconM(CollectionPolicy):
    name = "reconm"
    read_roles = frozenset({"Admin", "Finance"})
    write_roles = frozenset({"Admin", "Finance"})
    gate_name = "Finance"
