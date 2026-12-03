"""Automated verification suite for Ask One Radar database retrieval engine."""

import sys
from pathlib import Path

# Ensure api path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.chat_retrieval import retrieve_database_context


def test_retrieval_leaves():
    res = retrieve_database_context("Who applied for leave or is on leave?")
    assert "### MATCHED MODULE DATA FROM DATABASE" in res
    assert "LEAVES" in res
    assert "Priya Patel" in res or "em_priya" in res
    assert "Personal family event" in res
    print("PASS: test_retrieval_leaves")


def test_retrieval_visitors():
    res = retrieve_database_context("Who is currently visiting our office on site?")
    assert "VISITS" in res
    assert "Klaus Becker" in res
    assert "On site" in res
    assert "BASF SE" in res
    print("PASS: test_retrieval_visitors")


def test_retrieval_tasks_and_projects():
    res = retrieve_database_context("What projects and tasks are currently active?")
    assert "PROJECTS" in res or "TASKS" in res
    assert "BASF Annual Export Supply Q4" in res or "EU REACH" in res
    assert "tsk_001" in res or "Ashish Kumar" in res
    print("PASS: test_retrieval_tasks_and_projects")


def test_retrieval_chemlib_and_pricing():
    res = retrieve_database_context("What chemicals are in our library and what are prices for Acetic acid?")
    assert "CHEMLIB" in res
    assert "Propylene glycol monomethyl ether acetate" in res or "PGMEA" in res
    assert "RMPRICES" in res
    assert "Acetic acid" in res
    print("PASS: test_retrieval_chemlib_and_pricing")


def test_retrieval_invoices_and_orders():
    res = retrieve_database_context("What are our latest invoices and orders?")
    assert "INVOICES" in res or "ORDERS" in res
    assert "OC/26-27/0001" in res or "OC-0001" in res
    print("PASS: test_retrieval_invoices_and_orders")


def test_retrieval_entity_search():
    res = retrieve_database_context("Tell me everything about Priya")
    assert "Priya Patel" in res
    assert "ou_rd" in res or "Senior Chemical Research Scientist" in res
    print("PASS: test_retrieval_entity_search")


def test_retrieval_trade_data():
    res = retrieve_database_context("What trade data and customs records do we have for China?")
    assert "COMTRADE" in res or "UN COMTRADE" in res
    print("PASS: test_retrieval_trade_data")


if __name__ == "__main__":
    test_retrieval_leaves()
    test_retrieval_visitors()
    test_retrieval_tasks_and_projects()
    test_retrieval_chemlib_and_pricing()
    test_retrieval_invoices_and_orders()
    test_retrieval_entity_search()
    test_retrieval_trade_data()
    print("\nALL RETRIEVAL ENGINE TESTS PASSED SUCCESSFULLY!")

