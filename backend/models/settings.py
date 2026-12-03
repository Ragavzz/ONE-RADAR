"""Settings collection — the workspace singleton document (id "main").

Company details, reference FX rate and order rules. Any signed-in user may
read it (rates appear across every view); the React settings view is
Admin-gated, so in practice only admins write.
"""

from .base import CollectionPolicy


class Settings(CollectionPolicy):
    name = "settings"
    write_roles = frozenset({"Admin"})
    gate_name = "Admin"
