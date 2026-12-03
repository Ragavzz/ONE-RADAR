"""News collection — Annotated market news items shown on the dashboard.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class News(CollectionPolicy):
    name = "news"
