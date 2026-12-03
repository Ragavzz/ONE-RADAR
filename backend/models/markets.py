"""Markets collection — Target market profiles: duties, licences and demand notes per country.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Markets(CollectionPolicy):
    name = "markets"
