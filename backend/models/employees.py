from .base import CollectionPolicy


class Employees(CollectionPolicy):
    name = "employees"
    write_roles = frozenset({"Admin", "HR"})
    gate_name = "HR"

