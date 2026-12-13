"""/api/health is public (container healthcheck): it must not expose tenant data."""

from __future__ import annotations

from fastapi.testclient import TestClient

from agentkit_console.app import create_app
from agentkit_console.auth import IAMConfig
from agentkit_console.store import ConsoleStore


def test_public_health_exposes_nothing_about_projects_or_orgs() -> None:
    store = ConsoleStore("sqlite:///:memory:")
    store.upsert_project("secret-repo", "Secret", owner="boss@corp.io", org_id="org_other", github_repo_full_name="corp/secret-repo")
    iam = IAMConfig("https://auth.example/realms/x", "c", "s", "https://x/cb", "sec", frozenset(), frozenset())
    r = TestClient(create_app(store=store, iam_config=iam)).get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
    for needle in ("secret-repo", "boss@corp.io", "org_other", "corp/secret"):
        assert needle not in r.text
