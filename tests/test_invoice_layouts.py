"""Layouts without simple labels, and credit notes."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend.server import create_app
from conftest import auth_headers
from muhaiminx.invoice_labels import is_credit_note, read_labels

LAYOUT = """Example Middle East LLC
32687 Dubai
Invoice to
COMPANY NAME
Tax Invoice
Total amount USD 105,000.00     =     AED  385,665.00
"""


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(db_path=tmp_path / "t.db", uploads_dir=tmp_path / "u", seed_demo_data=False))


def _bulk(client, text: str) -> dict:
    res = client.post("/invoice/bulk", files={"file": ("a.txt", text.encode())}, data={"auto_sign": "true"},
                      headers=auth_headers(client, "finance"))
    assert res.status_code == 200, res.text
    return res.json()["results"][0]


def test_supplier_and_total_without_labels(client):
    result = _bulk(client, LAYOUT)
    assert (result["vendor"], result["amount"], result["currency"]) == ("Example Middle East LLC", 105000.0, "USD")
    assert result["status"] == "STEP_UP_REVIEW"


def test_customer_name_is_not_taken_as_supplier():
    assert "vendor_name" not in read_labels("Invoice to\nBuyer Trading LLC\nTotal: AED 10.00")


def test_credit_note_is_never_auto_paid(client):
    result = _bulk(client, "Supplier: Demo LLC\nTax Credit Note\nTotal: AED 100.00\n")
    assert result["status"] == "STEP_UP_REVIEW"
    assert "CREDIT_NOTE" in result["signals_detected"]


def test_mentioning_credit_notes_is_not_a_credit_note():
    assert not is_credit_note("Invoices and credit notes follow local rules.\nTax Invoice")
