from .base import CollectionPolicy


class ApSettings(CollectionPolicy):
    name = "apsettings"
    write_roles = frozenset({"Admin"})
    gate_name = "Admin"

