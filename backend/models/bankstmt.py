from .base import CollectionPolicy


class BankStmt(CollectionPolicy):
    name = "bankstmt"
    read_roles = frozenset({"Admin", "Finance"})
    write_roles = frozenset({"Admin", "Finance"})
    gate_name = "Finance"
