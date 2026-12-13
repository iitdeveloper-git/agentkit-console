import pytest


@pytest.fixture(autouse=True)
def _allow_no_auth_by_default(monkeypatch):
    """Legacy tests build server apps without IAM; tests that check fail-closed delete this."""
    monkeypatch.setenv("AGENTKIT_ALLOW_NO_AUTH", "1")
