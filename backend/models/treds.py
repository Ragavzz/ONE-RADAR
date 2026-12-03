from .base import CollectionPolicy


class Treds(CollectionPolicy):
    name = "treds"
    read_roles = frozenset({"Admin", "Finance"})
    write_roles = frozenset({"Admin", "Finance"})
    gate_name = "Finance"

