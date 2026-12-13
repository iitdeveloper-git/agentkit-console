"""Server mode must fail closed: no IAM / no session secret => refuse to start; OAuth state expires."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from agentkit_console.app import create_app
from agentkit_console.auth import IAMConfig
from agentkit_console.store import ConsoleStore

IAM_ON = IAMConfig("https://auth.example/realms/x", "cid", "sec", "https://x/auth/callback", "s3cret", frozenset(), frozenset())
IAM_OFF = IAMConfig("", "", "", "", "s3cret", frozenset(), frozenset())


def test_server_mode_without_iam_refuses_to_start(monkeypatch) -> None:
    monkeypatch.delenv("AGENTKIT_ALLOW_NO_AUTH", raising=False)
    with pytest.raises(RuntimeError, match="IAM"):
        create_app(store=ConsoleStore("sqlite:///:memory:"), iam_config=IAM_OFF)


def test_server_mode_without_iam_allowed_only_with_explicit_override(monkeypatch) -> None:
    monkeypatch.setenv("AGENTKIT_ALLOW_NO_AUTH", "1")
    create_app(store=ConsoleStore("sqlite:///:memory:"), iam_config=IAM_OFF)


def test_local_mode_without_iam_still_starts(tmp_path) -> None:
    create_app([tmp_path])


def test_server_mode_env_iam_requires_explicit_session_secret(monkeypatch) -> None:
    monkeypatch.delenv("AGENTKIT_ALLOW_NO_AUTH", raising=False)
    monkeypatch.setenv("IAM_ISSUER", "https://auth.example/realms/x")
    monkeypatch.setenv("IAM_CLIENT_ID", "cid")
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        create_app(store=ConsoleStore("sqlite:///:memory:"))


def test_oauth_state_expires_and_is_bounded() -> None:
    app = create_app(store=ConsoleStore("sqlite:///:memory:"), iam_config=IAM_ON)
    c = TestClient(app, follow_redirects=False)
    states = app.state.oauth_states
    for _ in range(1500):
        assert c.get("/auth/login").status_code == 302
    assert len(states) <= 1000
    stale = next(iter(states))
    states[stale] = time.time() - 3600
    assert c.get(f"/auth/callback?code=x&state={stale}").status_code == 400
