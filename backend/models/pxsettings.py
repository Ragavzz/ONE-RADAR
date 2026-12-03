from .base import CollectionPolicy


class PxSettings(CollectionPolicy):
    name = "pxsettings"
    write_roles = frozenset({"Admin"})
    gate_name = "Admin"
