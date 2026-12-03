"""Collection policy base.

One Radar stores documents as schema-flexible JSON: the workspace is a live
business dataset whose record shapes evolve (the legacy app stored any
object). Production hardening therefore enforces structure-level invariants
(JSON object, explicit id, size limits) and *role* policy per model, while
deliberately not rejecting unknown fields.
"""


class CollectionPolicy:
    """Who may read/write a collection and how it is named in storage.

    Subclasses simply override the class attributes, e.g.::

        class Orders(CollectionPolicy):
            name = "orders"

    ``None`` roles mean every signed-in user is allowed.
    """

    name: str
    # None = every signed-in user; otherwise the set of allowed roles.
    read_roles: frozenset[str] | None = None
    write_roles: frozenset[str] | None = None
    # Human name used in 403 error messages, e.g. "Finance role required".
    gate_name: str = "Admin"

    def allows_read(self, role: str | None) -> bool:
        return self.read_roles is None or role in self.read_roles

    def allows_write(self, role: str | None) -> bool:
        return self.write_roles is None or role in self.write_roles
