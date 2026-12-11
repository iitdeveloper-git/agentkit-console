"""Regression tests for scripts/agents telemetry (run in a throwaway git repo)."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "agents"


def _log(repo: Path, model: str, summary: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENT_", "AGENTKIT_"))}
    env |= {
        "AGENTKIT_DISABLE_BG": "1",
        "AGENT_SESSION_ID": "s1",
        "AGENT_RUNTIME": "claude",
        "AGENT_MODEL": model,
    }
    subprocess.run(
        [sys.executable, str(repo / "scripts" / "agents" / "log-event"), "--agent", "builder",
         "--task-id", "T-1", "--event-type", "gate", "--summary", summary],
        cwd=repo, env=env, check=True,
    )
    return json.loads((repo / "logs" / "events.jsonl").read_text(encoding="utf-8").splitlines()[-1])


def _repo(tmp_path: Path) -> Path:
    shutil.copytree(SCRIPTS, tmp_path / "scripts" / "agents", ignore=shutil.ignore_patterns("__pycache__"))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def test_sendrin_keys_are_redacted(tmp_path):
    row = _log(_repo(tmp_path), "claude-opus-5-5", "key sendrin_abc123.def456")
    assert "sendrin_abc123" not in row["summary"]


def test_unknown_model_does_not_overwrite_session_model(tmp_path):
    repo = _repo(tmp_path)
    _log(repo, "claude-opus-5-5", "first")
    for later in ("unknown", "DEFAULT", ""):
        assert _log(repo, later, "later")["model"] == "claude-opus-5-5"


def test_jwt_and_keyword_secrets_are_redacted_without_crashing(tmp_path):
    repo = _repo(tmp_path)
    jwt = ".".join(["eyJ" + "a" * 12, "b" * 12, "c" * 12])
    for text in (f"auth failed for {jwt}", f"token={jwt}"):
        assert jwt not in _log(repo, "claude-opus-5-5", text)["summary"]
    assert _log(repo, "claude-opus-5-5", "password=hunter22")["summary"] == "password=[REDACTED]"
