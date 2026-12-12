"""Tests for P3 remote server mode: /api/v1/ingest, scoped tokens, IAM auth, and Sendrin/fallback alerts."""

from __future__ import annotations

import json
from unittest import mock

from fastapi.testclient import TestClient

from agentkit_console.alerts import dispatch_alerts
from agentkit_console.app import create_app
from agentkit_console.auth import COOKIE_NAME, IAMConfig, sign_session
from agentkit_console.ingest import MAX_PAYLOAD_BYTES, SlidingWindowRateLimiter
from agentkit_console.store import ConsoleStore


def _make_store(tmp_path) -> ConsoleStore:
    return ConsoleStore(f"sqlite:///{tmp_path / 'console_server.db'}")


def test_ingest_idempotent_server_identity_and_write_only_scope(tmp_path) -> None:
    store = _make_store(tmp_path)
    raw_tok, _ = store.create_token("sendrin", "ravi", role="owner")
    app = create_app(store=store, iam_config=IAMConfig("", "", "", "", "sec", frozenset(), frozenset()))
    client = TestClient(app)

    batch = {
        "events": [
            {
                "event_id": "ev-1",
                "ts": "2026-12-12T10:00:00Z",
                "repo": "spoofed-repo",
                "developer_id": "spoofed-dev",
                "agent": "builder",
                "task_id": "TASK-101",
                "event_type": "token_usage",
                "tokens_estimate": 1200,
                "tokens_status": "recorded",
                "cost_usd": 0.035,
            }
        ]
    }
    r1 = client.post("/api/v1/ingest", json=batch, headers={"Authorization": f"Bearer {raw_tok}"})
    assert r1.status_code == 200
    assert r1.json()["inserted"] == 1
    assert r1.json()["developer_id"] == "ravi"
    assert r1.json()["repo_id"] == "sendrin"

    # Idempotent retry -> 0 inserted, 1 duplicate
    r2 = client.post("/api/v1/ingest", json=batch, headers={"Authorization": f"Bearer {raw_tok}"})
    assert r2.status_code == 200
    assert r2.json()["inserted"] == 0
    assert r2.json()["duplicates"] == 1

    # Write-only token cannot read console endpoints
    assert client.get("/api/overview", headers={"Authorization": f"Bearer {raw_tok}"}).status_code == 403
    assert client.get("/api/events", headers={"Authorization": f"Bearer {raw_tok}"}).status_code == 403

    # Unauthenticated read works when IAM is disabled, and shows server-derived identity
    ev_resp = client.get("/api/events").json()
    assert ev_resp["events"][0]["developer_id"] == "ravi"
    assert ev_resp["events"][0]["repo_id"] == "sendrin"
    assert ev_resp["events"][0]["tokens_status"] == "recorded"
    assert ev_resp["events"][0]["cost_usd"] == 0.035
    store.close()


def test_token_rotate_revoke_rate_limit_size_and_schema(tmp_path) -> None:
    store = _make_store(tmp_path)
    raw1, rec1 = store.create_token("agentkit", "dev1")
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60.0)
    app = create_app(store=store, iam_config=IAMConfig("", "", "", "", "sec", frozenset(), frozenset()), rate_limiter=limiter)
    client = TestClient(app)

    # Invalid negative cost_usd rejected
    bad = client.post(
        "/api/v1/ingest",
        json={"events": [{"event_id": "e-bad", "event_type": "tool_call", "cost_usd": -1.5}]},
        headers={"Authorization": f"Bearer {raw1}"},
    )
    assert bad.status_code == 400

    # Oversized payload rejected with 413
    big = client.post(
        "/api/v1/ingest",
        content=b"{" + b" " * MAX_PAYLOAD_BYTES + b"}",
        headers={"Authorization": f"Bearer {raw1}", "Content-Type": "application/json"},
    )
    assert big.status_code == 413

    # Rate limit: 2 allowed on raw2, 3rd returns 429
    ok_body = {"events": [{"event_id": "e-1", "event_type": "tool_call"}]}
    rotated = store.rotate_token(rec1["token_id"])
    assert rotated is not None
    raw2, rec2 = rotated
    assert client.post("/api/v1/ingest", json=ok_body, headers={"Authorization": f"Bearer {raw1}"}).status_code == 401
    assert client.post("/api/v1/ingest", json=ok_body, headers={"Authorization": f"Bearer {raw2}"}).status_code == 200
    assert client.post("/api/v1/ingest", json=ok_body, headers={"Authorization": f"Bearer {raw2}"}).status_code == 200
    assert client.post("/api/v1/ingest", json=ok_body, headers={"Authorization": f"Bearer {raw2}"}).status_code == 429

    # Revoke new token -> 401
    assert store.revoke_token(rec2["token_id"]) is True
    assert client.post("/api/v1/ingest", json=ok_body, headers={"Authorization": f"Bearer {raw2}"}).status_code == 401
    store.close()


def test_iam_auth_protects_reads_and_allows_signed_session(tmp_path) -> None:
    store = _make_store(tmp_path)
    iam = IAMConfig(
        issuer="https://auth.iitdeveloper.com/realms/iitd",
        client_id="agentkit-console",
        client_secret="secret",
        redirect_uri="https://console.iitdeveloper.com/auth/callback",
        session_secret="test-session-secret",
        owner_emails=frozenset({"ravi@iitdeveloper.com"}),
        cto_emails=frozenset(),
    )
    app = create_app(store=store, iam_config=iam)
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/overview").status_code == 401
    assert client.get("/", follow_redirects=False).status_code == 302

    cookie = sign_session({"sub": "u1", "email": "ravi@iitdeveloper.com", "name": "Ravi", "role": "owner"}, iam.session_secret)
    client.cookies.set(COOKIE_NAME, cookie)
    assert client.get("/api/overview").status_code == 200
    me = client.get("/api/me").json()
    assert me["authenticated"] is True
    assert me["user"]["role"] == "owner"
    store.close()


def test_alerts_sendrin_primary_fallback_and_dedup(tmp_path) -> None:
    store = _make_store(tmp_path)
    tok, _ = store.create_token("sendrin", "ravi")
    rec = store.authenticate_ingest_token(tok)
    assert rec is not None
    store.ingest_events(
        rec,
        [{"event_id": f"blk-{i}", "event_type": "guardrail_blocked", "result": "blocked", "agent": "builder"} for i in range(3)],
    )

    with (
        mock.patch("agentkit_console.alerts.send_via_sendrin", return_value=False),
        mock.patch("agentkit_console.alerts.send_via_fallback", return_value="postal-smtp"),
    ):
        sent = dispatch_alerts(store, cooldown_minutes=60)
        assert len(sent) == 1
        assert sent[0]["channel"] == "postal-smtp"
        assert sent[0]["fallback_used"] is True

        # Deduplicated within cooldown
        sent_again = dispatch_alerts(store, cooldown_minutes=60)
        assert sent_again == []

    store.close()


def test_self_service_tokens_api_and_developer_isolation(tmp_path) -> None:
    store = _make_store(tmp_path)
    iam = IAMConfig(
        issuer="https://auth.iitdeveloper.com/realms/iitd",
        client_id="agentkit-console",
        client_secret="secret",
        redirect_uri="https://agentkit.iitdeveloper.com/auth/callback",
        session_secret="test-session-secret",
        owner_emails=frozenset({"ravi@iitdeveloper.com"}),
        cto_emails=frozenset(),
    )
    app = create_app(store=store, iam_config=iam)
    owner_client = TestClient(app)
    dev_client = TestClient(app)

    owner_client.cookies.set(COOKIE_NAME, sign_session({"sub": "u1", "email": "ravi@iitdeveloper.com", "name": "Ravi", "role": "owner"}, iam.session_secret))
    dev_client.cookies.set(COOKIE_NAME, sign_session({"sub": "u2", "email": "dev@iitdeveloper.com", "name": "Dev", "role": "developer"}, iam.session_secret))

    r_own = owner_client.post("/api/tokens", json={"repo_id": "sendrin"})
    assert r_own.status_code == 200
    own_tok_id = r_own.json()["record"]["token_id"]
    own_raw = r_own.json()["token"]

    r_dev = dev_client.post("/api/tokens", json={"repo_id": "agentkit", "developer_id": "spoofed", "role": "owner"})
    assert r_dev.status_code == 200
    assert r_dev.json()["record"]["developer_id"] == "dev@iitdeveloper.com"
    assert r_dev.json()["record"]["role"] == "developer"

    # Developer only sees their own token, cannot revoke owner's token
    assert len(dev_client.get("/api/tokens").json()["tokens"]) == 1
    assert len(owner_client.get("/api/tokens").json()["tokens"]) == 2
    assert dev_client.post(f"/api/tokens/{own_tok_id}/revoke").status_code == 403

    # Write-only ingest token cannot call /api/tokens
    assert TestClient(app).get("/api/tokens", headers={"Authorization": f"Bearer {own_raw}"}).status_code == 403
    store.close()


def test_sendrin_dispatch_matches_docs_api_contract(monkeypatch) -> None:
    from agentkit_console.alerts import send_via_sendrin

    monkeypatch.setenv("SENDRIN_API_URL", "https://api.sendrin.com")
    monkeypatch.setenv("SENDRIN_API_KEY", "sk_test_sendrin")
    monkeypatch.setenv("SENDRIN_EVENT_KEY", "agentkit.alert")
    monkeypatch.setenv("SENDRIN_CHANNEL", "email")
    monkeypatch.setenv("SENDRIN_RECIPIENT_EMAIL", "ravi@iitdeveloper.com")

    captured: dict = {}

    class _Resp:
        status_code = 202

    class _Client:
        def __init__(self, timeout=5.0): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return _Resp()

    with mock.patch("agentkit_console.alerts.httpx.Client", _Client):
        assert send_via_sendrin("Stale builder", "No activity 20m", "warning", idempotency_key="agentkit-stale-1") is True

    assert captured["url"] == "https://api.sendrin.com/api/v1/notifications"
    assert captured["headers"]["Authorization"] == "Bearer sk_test_sendrin"
    assert captured["headers"]["Idempotency-Key"] == "agentkit-stale-1"
    assert captured["json"]["event_key"] == "agentkit.alert"
    assert captured["json"]["channel"] == "email"
    assert captured["json"]["recipient"] == {"email": "ravi@iitdeveloper.com"}
    assert captured["json"]["data"]["title"] == "Stale builder"
