"""Role-based access: the role comes from the signed-in user's database record only."""

import json

import pytest
from fastapi.testclient import TestClient

from backend.server import create_app

ROLES = ("CFO", "Finance", "Compliance", "Admin")


@pytest.fixture
def client(tmp_path, monkeypatch):
    for role in ROLES:
        monkeypatch.setenv(f"MUHAIMINX_{role.upper()}_PASSWORD", f"pw-{role}")
    return TestClient(create_app(db_path=tmp_path / "t.db", uploads_dir=tmp_path / "u", seed_demo_data=True))


def login(client, role):
    """The real email + password + MFA flow."""
    first = client.post("/auth/login", json={"email": f"{role.lower()}@muhaiminx.io", "password": f"pw-{role}"}).json()
    token = client.post("/auth/mfa/verify", json={"challenge_token": first["challenge_token"],
                                                  "code": first["demo_mfa_code"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def decide(client, headers, decision="APPROVED", **extra):
    return client.post("/cfo/approve", headers=headers, json={
        "invoice_id": "INV-2026-1002", "decision": decision, "signature": "x" * 32, **extra})


@pytest.mark.parametrize("role", ["Finance", "Compliance", "Admin"])
@pytest.mark.parametrize("decision", ["APPROVED", "REJECTED"])
def test_only_cfo_can_decide(client, role, decision):
    h = login(client, role)
    assert decide(client, h, decision, cfo_id="USR-CFO-01", role="CFO").status_code == 403
    assert client.post("/cfo/approve?role=CFO", headers={**h, "X-Role": "CFO"}, json={
        "invoice_id": "INV-2026-1002", "decision": decision, "signature": "x" * 32}).status_code == 403
    sign = client.get("/cfo/sign-helper", params={"invoice_id": "INV-2026-1002", "decision": decision}, headers=h)
    assert sign.status_code == 403
    last = client.app.state.db.list_actions()[0]
    assert (last["role"], last["outcome"]) == (role, "DENIED")


def test_cfo_approves_and_audit_names_the_real_user(client):
    h = login(client, "CFO")
    r = decide(client, h, cfo_id="USR-FIN-01")  # a forged id in the body is ignored
    assert r.status_code == 200 and r.json()["cfo_id"] == "USR-CFO-01"
    row = client.get("/approvals", headers=h).json()["approvals"][0]
    assert row["actor_role"] == "CFO"
    log = client.get("/audit/actions", headers=h).json()["actions"][0]
    assert (log["user_id"], log["role"], log["action"]) == ("USR-CFO-01", "CFO", "APPROVED")


def test_token_role_claim_is_not_trusted(client):
    forged = client.app.state.tokens.issue({"typ": "session", "sub": "USR-FIN-01", "role": "CFO"})
    assert decide(client, {"Authorization": f"Bearer {forged}"}).status_code == 403


@pytest.mark.parametrize("role,expected", [("Finance", 200), ("CFO", 403), ("Compliance", 403), ("Admin", 403)])
def test_upload_and_analyze_permissions(client, role, expected):
    h = login(client, role)
    body = json.dumps({"invoice_id": "R-1", "vendor_id": "VENDOR-001", "amount": 10})
    assert client.post("/invoice/bulk", headers=h, files={"file": ("a.json", body)}).status_code == expected
    assert client.post("/invoice/upload", headers=h, data={"payload": body}).status_code == expected
    assert client.post("/agent/analyze", headers=h, json={"payload": body}).status_code == expected


@pytest.mark.parametrize("path", ["/invoices", "/analytics", "/anomalies", "/approvals", "/receipts",
                                  "/audit/verify", "/audit/tamper-events", "/audit/actions", "/notifications",
                                  "/notifications/stream", "/vendor/VENDOR-001/risk", "/users"])
def test_data_endpoints_need_a_session(client, path):
    assert client.get(path).status_code == 401


def test_compliance_can_read_audit_logs(client):
    h = login(client, "Compliance")
    for path in ("/invoices", "/audit/verify", "/audit/actions", "/anomalies", "/receipts"):
        assert client.get(path, headers=h).status_code == 200


def test_demo_names_update_in_an_existing_database_without_touching_role_or_password(client):
    db = client.app.state.db
    with db._tx() as conn:
        conn.execute("UPDATE USERS SET display_name = 'David Chen (Finance)' WHERE id = 'USR-FIN-01'")
    before = db.get_user_by_id("USR-FIN-01")
    db._seed_default_users()
    after = db.get_user_by_id("USR-FIN-01")
    assert after["display_name"] == "Mohamed Afiq (Finance)"
    assert (after["role"], after["password_hash"]) == (before["role"], before["password_hash"])
    assert [u["display_name"] for u in sorted(db.list_users(), key=lambda u: u["id"])] == [
        "Jasmine Fathima (Admin)", "Hakkeem (CFO)", "Nabishal Begum (Compliance)", "Mohamed Afiq (Finance)"]
