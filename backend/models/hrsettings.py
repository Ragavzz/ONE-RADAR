from .base import CollectionPolicy


class HrSettings(CollectionPolicy):
    name = "hrsettings"
    write_roles = frozenset({"Admin", "HR"})
    gate_name = "HR"
