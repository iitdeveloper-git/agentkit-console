"""Tests for Phase 4: Audited UI Approvals, RBAC, GitHub PR review bridge, and cross-org isolation."""

from __future__ import annotations

from unittest import mock

from fastapi.testclient import TestClient

from agentkit_console.app import create_app
from agentkit_console.auth import COOKIE_NAME, IAMConfig, sign_session
from agentkit_console.github_sync import GitHubAppConfig
from agentkit_console.store import ConsoleStore


def test_ui_approvals_rbac_github_bridge_and_audit(tmp_path) -> None:
    store = ConsoleStore(f"sqlite:///{tmp_path / 'p4.db'}")
    iam = IAMConfig("https://auth.iitdeveloper.com/realms/iitd", "c", "s", "https://agentkit.iitdeveloper.com/auth/callback", "sec", frozenset({"ceo@acme.io"}), frozenset())
    gh = GitHubAppConfig(app_id="12345", app_slug="agentkit-console", private_key="fake-key", webhook_secret="whsec")
    app = create_app(store=store, iam_config=iam, github_config=gh)

    ceo = TestClient(app)
    member = TestClient(app)
    stranger = TestClient(app)

    ceo.cookies.set(COOKIE_NAME, sign_session({"sub": "u1", "email": "ceo@acme.io", "name": "CEO", "role": "owner"}, iam.session_secret))
    member.cookies.set(COOKIE_NAME, sign_session({"sub": "u2", "email": "dev@acme.io", "name": "Dev", "role": "developer"}, iam.session_secret))
    stranger.cookies.set(COOKIE_NAME, sign_session({"sub": "u3", "email": "other@other.io", "name": "Other", "role": "developer"}, iam.session_secret))

    # Setup GitHub-connected project + waiting-owner task
    ceo.get("/api/github/callback?installation_id=777", follow_redirects=False)
    store.upsert_project("sendrin", "Sendrin", org_id="org_iitdeveloper", onboarding_mode="github", github_repo_full_name="iitdeveloper-git/sendrin")
    store.replace_synced_tasks(
        "org_iitdeveloper",
        "sendrin",
        [{"task_id": "TASK-009", "title": "Fairness", "risk": "High", "status": "waiting-owner", "pr_number": 72, "head_sha": "sha72"}],
    )

    # Invite member into org_iitdeveloper
    inv = ceo.post("/api/orgs/invites", json={"email": "dev@acme.io", "role": "member"}).json()
    member.post("/api/orgs/invites/accept", json={"token": inv["invite_token"]})

    # Member (non-admin) -> 403
    assert member.post("/api/approvals", json={"repo_id": "sendrin", "task_id": "TASK-009", "action": "approve"}, headers={"X-Org-Id": "org_iitdeveloper"}).status_code == 403
    # Stranger (different org) -> 404
    assert stranger.post("/api/approvals", json={"repo_id": "sendrin", "task_id": "TASK-009", "action": "approve"}).status_code == 404

    # CEO approves & merges -> calls GitHub + records audit + updates synced_tasks status
    with (
        mock.patch("agentkit_console.app.get_installation_token", return_value="ghs_tok"),
        mock.patch("agentkit_console.app.submit_pr_decision", return_value={"github_status": "merged"}) as pr_mock,
        mock.patch("agentkit_console.app.send_via_sendrin", return_value=True),
    ):
        resp = ceo.post(
            "/api/approvals",
            json={"repo_id": "sendrin", "task_id": "TASK-009", "action": "approve", "merge": True},
        )
    assert resp.status_code == 200
    audit = resp.json()["audit"]
    assert audit["github_status"] == "merged"
    assert audit["commit_sha"] == "sha72"
    assert audit["actor_email"] == "ceo@acme.io"
    pr_mock.assert_called_once()

    # Audit endpoint & task status updated
    assert len(ceo.get("/api/approvals/audit").json()["audit"]) == 1
    assert ceo.get("/api/tasks").json()["tasks"][0]["status"] == "done"
    store.close()
