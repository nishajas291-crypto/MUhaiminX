import pytest
from fastapi.testclient import TestClient

from backend.server import create_app
from conftest import auth_headers

DENIED = "Access denied: Only Finance can upload invoices"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(db_path=tmp_path / "t.db", uploads_dir=tmp_path / "u", seed_demo_data=False))


def calls(client, headers):
    invoice = '{"invoice_id":"R-1","vendor_id":"V-1","amount":10}'
    yield client.post("/invoice/upload", headers=headers, data={"payload": invoice})
    yield client.post("/invoice/bulk", headers=headers, files={"file": ("a.json", invoice)})
    yield client.post("/agent/analyze", headers=headers, json={"payload": invoice})


@pytest.mark.parametrize("role", ["Admin", "Compliance", "CFO"])
def test_only_finance_may_upload(client, role):
    for response in calls(client, auth_headers(client, role)):
        assert (response.status_code, response.json()["detail"]) == (403, DENIED)


def test_finance_may_upload(client):
    for response in calls(client, auth_headers(client, "Finance")):
        assert response.status_code == 200, response.text


def test_upload_page_is_served(client):
    assert client.get("/upload").status_code == 200
