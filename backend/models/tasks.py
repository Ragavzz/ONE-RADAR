"""Tasks collection — CRM tasks, calls, meetings, visits, and follow-ups.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Tasks(CollectionPolicy):
    name = "tasks"

