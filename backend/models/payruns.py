from .base import CollectionPolicy


class Payruns(CollectionPolicy):
    name = "payruns"
    read_roles = frozenset({"Admin", "HR", "Finance"})
    write_roles = frozenset({"Admin", "HR"})
    gate_name = "HR"

