"""A workspace must never mint ingest tokens for a repo owned by another workspace."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agentkit_console.app import create_app
from agentkit_console.auth import COOKIE_NAME, IAMConfig, sign_session
from agentkit_console.store import ConsoleStore


def _client(app, iam, sub: str, email: str) -> TestClient:
    c = TestClient(app)
    c.cookies.set(COOKIE_NAME, sign_session({"sub": sub, "email": email, "name": sub, "role": "developer"}, iam.session_secret))
    return c


def test_store_refuses_token_for_repo_owned_by_another_org() -> None:
    store = ConsoleStore("sqlite:///:memory:")
    store.upsert_project("sendrin", "Sendrin", org_id="org_victim")
    with pytest.raises(PermissionError):
        store.create_token("sendrin", "attacker", role="admin", org_id="org_attacker")
    assert store.list_tokens(org_id="org_victim") == []


def test_api_cannot_mint_token_or_project_for_another_orgs_repo(tmp_path) -> None:
    store = ConsoleStore(f"sqlite:///{tmp_path / 'iso.db'}")
    iam = IAMConfig("https://auth.example/realms/x", "c", "s", "https://x/auth/callback", "sec", frozenset({"ceo@acme.io"}), frozenset())
    app = create_app(store=store, iam_config=iam)
    ceo = _client(app, iam, "u1", "ceo@acme.io")
    outsider = _client(app, iam, "u9", "outsider@evil.io")  # gets own workspace (admin)

    store.upsert_project("sendrin", "Sendrin", org_id="org_iitdeveloper")

    r = outsider.post("/api/tokens", json={"repo_id": "sendrin"})
    assert r.status_code == 403
    assert "token" not in r.json()
    r = outsider.post("/api/projects", json={"repo_id": "sendrin"})
    assert r.status_code == 403
    assert "ingest_token" not in r.json()
    assert store.list_tokens(org_id="org_iitdeveloper") == []

    # Legitimate owner of the repo still can.
    assert ceo.post("/api/tokens", json={"repo_id": "sendrin"}).status_code == 200
