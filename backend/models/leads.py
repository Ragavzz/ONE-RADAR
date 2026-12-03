"""Leads collection — CRM pipeline leads with stage, probability and activity log.

Storage policy lives here so the generic CRUD router in routers/collections.py
can enforce role gates per model without hard-coding collection names there.
"""

from .base import CollectionPolicy


class Leads(CollectionPolicy):
    name = "leads"
