"""Tests for Phase 2: GitHub App installation, signed webhooks, and repo task/PR/CI sync."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from unittest import mock

from fastapi.testclient import TestClient

from agentkit_console.app import create_app
from agentkit_console.auth import COOKIE_NAME, IAMConfig, sign_session
from agentkit_console.github_sync import GitHubAppConfig, sync_github_repo, verify_github_signature
from agentkit_console.store import ConsoleStore


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def _gh_sig(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


class _FakeResp:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class _FakeGitHubClient:
    def get(self, url: str, headers=None):
        if url.endswith("/contents/ecosystem.yaml"):
            return _FakeResp(200, {"encoding": "base64", "content": _b64("profile: full\nproject:\n  display_name: Sendrin\n  product: Sendrin\n")})
        if "/pulls?" in url:
            return _FakeResp(200, [
                {
                    "number": 72,
                    "title": "feat: TASK-009 tenant fairness",
                    "html_url": "https://github.com/iitdeveloper-git/sendrin/pull/72",
                    "state": "open",
                    "merged_at": None,
                    "head": {"ref": "feature/TASK-009", "sha": "abc1234"},
                }
            ])
        if "/commits/abc1234/check-runs" in url:
            return _FakeResp(200, {"check_runs": [{"status": "completed", "conclusion": "failure"}]})
        if url.endswith("/contents/tasks/waiting-owner"):
            return _FakeResp(200, [{"name": "TASK-009.md"}])
        if url.endswith("/contents/tasks/waiting-owner/TASK-009.md"):
            md = "# TASK-009: Per-tenant fairness\n- Risk: High\n- Owner agent: builder\n- Claimed by: builder\n"
            return _FakeResp(200, {"encoding": "base64", "content": _b64(md)})
        return _FakeResp(404, {})

    def close(self):
        pass


def test_github_signature_verification() -> None:
    body = b'{"ref":"refs/heads/dev"}'
    sig = _gh_sig(body, "whsec_test")
    assert verify_github_signature(body, sig, "whsec_test") is True
    assert verify_github_signature(body + b"x", sig, "whsec_test") is False
    assert verify_github_signature(body, sig, "wrong") is False
    assert verify_github_signature(body, None, "whsec_test") is False


def test_sync_github_repo_populates_tasks_prs_and_attention(tmp_path) -> None:
    store = ConsoleStore(f"sqlite:///{tmp_path / 'gh.db'}")
    res = sync_github_repo(
        store,
        org_id="org_iitdeveloper",
        full_name="iitdeveloper-git/sendrin",
        github_token="ghs_test",
        client=_FakeGitHubClient(),
    )
    assert res["synced_tasks"] == 1

    snap = store.build_server_snapshot(org_id="org_iitdeveloper")
    assert len(snap["tasks"]) == 1
    t = snap["tasks"][0]
    assert t["task_id"] == "TASK-009"
    assert t["risk"] == "High"
    assert t["pr_number"] == 72
    assert t["ci_status"] == "failing"
    assert any(a["task_id"] == "TASK-009" for a in snap["attention"])
    store.close()


def test_github_routes_and_signed_webhook_end_to_end(tmp_path) -> None:
    store = ConsoleStore(f"sqlite:///{tmp_path / 'gh_routes.db'}")
    iam = IAMConfig("https://auth.iitdeveloper.com/realms/iitd", "c", "s", "https://agentkit.iitdeveloper.com/auth/callback", "sec", frozenset({"ceo@acme.io"}), frozenset())
    gh = GitHubAppConfig(app_id="12345", app_slug="agentkit-console", private_key="fake-key", webhook_secret="whsec_123")
    app = create_app(store=store, iam_config=iam, github_config=gh)

    ceo = TestClient(app)
    ceo.cookies.set(COOKIE_NAME, sign_session({"sub": "u1", "email": "ceo@acme.io", "name": "CEO", "role": "owner"}, iam.session_secret))

    # Install callback links installation to CEO's org
    cb = ceo.get("/api/github/callback?installation_id=999", follow_redirects=False)
    assert cb.status_code == 302
    assert ceo.get("/api/github/status").json()["installations"][0]["installation_id"] == "999"

    # Unsigned or bad webhook signature -> 401
    bad_wh = TestClient(app).post("/api/webhooks/github", json={"installation": {"id": 999}}, headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": "sha256=bad"})
    assert bad_wh.status_code == 401

    # Valid signed push webhook triggers sync_github_repo
    payload = json.dumps({"installation": {"id": 999}, "repository": {"full_name": "iitdeveloper-git/sendrin"}}).encode("utf-8")
    with (
        mock.patch("agentkit_console.app.get_installation_token", return_value="ghs_tok"),
        mock.patch("agentkit_console.app.sync_github_repo", return_value={"repo_id": "sendrin", "synced_tasks": 3}) as sync_mock,
    ):
        ok_wh = TestClient(app).post(
            "/api/webhooks/github",
            content=payload,
            headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": _gh_sig(payload, "whsec_123"), "Content-Type": "application/json"},
        )
    assert ok_wh.status_code == 200
    assert ok_wh.json()["synced_tasks"] == 3
    sync_mock.assert_called_once()
    store.close()
