"""Only USD and AED can be checked against the CFO cap; others need the CFO."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend.server import create_app
from conftest import auth_headers


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(db_path=tmp_path / "t.db", uploads_dir=tmp_path / "u", seed_demo_data=False))


def _bulk(client, currency: str, amount: float) -> dict:
    body = {"invoice_id": f"CUR-{currency}", "vendor_id": "V-CUR", "vendor_name": "Currency Vendor",
            "amount": amount, "currency": currency}
    res = client.post("/invoice/bulk", files={"file": ("one.json", json.dumps(body).encode())},
                      data={"auto_sign": "true"}, headers=auth_headers(client, "finance"))
    assert res.status_code == 200, res.text
    return res.json()["results"][0]


@pytest.mark.parametrize("currency", ["KWD", "EUR", "GBP"])
def test_other_currency_goes_to_cfo(client, currency):
    result = _bulk(client, currency, 4900)
    assert result["status"] == "STEP_UP_REVIEW"
    assert "UNSUPPORTED_CURRENCY" in result["signals_detected"]


@pytest.mark.parametrize("currency", ["USD", "AED"])
def test_supported_currency_is_not_flagged(client, currency):
    assert "UNSUPPORTED_CURRENCY" not in _bulk(client, currency, 900)["signals_detected"]


def test_pasted_invoice_keeps_its_currency(client):
    body = {"invoice_id": "CUR-PASTE", "vendor_id": "V-CUR", "vendor_name": "Currency Vendor",
            "amount": 1260, "currency": "AED"}
    res = client.post("/invoice/upload", data={"payload": json.dumps(body)},
                      headers=auth_headers(client, "finance"))
    assert res.json()["invoice"]["currency"] == "AED"
