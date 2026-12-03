from .base import CollectionPolicy


class Payslips(CollectionPolicy):
    name = "payslips"
    write_roles = frozenset({"Admin", "HR"})
    gate_name = "HR"

