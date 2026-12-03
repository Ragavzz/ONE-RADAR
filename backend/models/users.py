"""Users collection — team accounts with credentials.

Special handling beyond the role gate (done in routers/collections.py):
credential fields (hash, salt) never leave the API, non-admins see only
their own record, and self-demotion/self-deletion is blocked.
"""

from .base import CollectionPolicy


class Users(CollectionPolicy):
    name = "users"
    # Any signed-in user may read (the router self-filters non-admins);
    # only Admins may create, change or delete accounts.
    write_roles = frozenset({"Admin"})
    gate_name = "Admin"
