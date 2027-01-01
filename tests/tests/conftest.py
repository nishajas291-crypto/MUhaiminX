import os
# Tests must never call live Gemini: fast, free, deterministic.
os.environ["GEMINI_API_KEY"] = ""
os.environ["GOOGLE_API_KEY"] = ""


def auth_headers(client, role="CFO"):
    """Session header for a seeded user, as issued after MFA."""
    user = client.app.state.db.get_user_by_email(f"{role.lower()}@muhaiminx.io")
    return {"Authorization": "Bearer " + client.app.state.tokens.issue({"typ": "session", "sub": user["id"]})}
