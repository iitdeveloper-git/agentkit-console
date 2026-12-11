"""Unit and FastAPI integration tests for AgentKit Console (P2 Local Mode)."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentkit_console.app import create_app
from agentkit_console.reader import _last_fetch_at, open_readonly_sqlite


def _seed_sqlite_repo(root: Path, name: str) -> Path:
    repo = root / name
    (repo / ".agentkit").mkdir(parents=True)
    (repo / "logs" / "discussions").mkdir(parents=True)
    (repo / "tasks" / "waiting-owner").mkdir(parents=True)
    (repo / "tasks" / "done").mkdir(parents=True)
    (repo / "docs" / "product").mkdir(parents=True)

    (repo / "ecosystem.yaml").write_text(f"project:\n  name: {name}\nprofile: full\n", encoding="utf-8")
    (repo / "docs" / "product" / "definition-of-sellable.md").write_text(
        "- [x] First item\n- [ ] Second item\n", encoding="utf-8"
    )
    (repo / "tasks" / "waiting-owner" / "TASK-101.md").write_text(
        "# TASK-101: Ship read-only console\n\n"
        "- Risk: Medium  - Size: M  - Owner agent: product-manager  - Claimed by: alice\n"
        "- Expected outcome: CEO sees all tasks cleanly\n"
        "- Outcome result: pending\n",
        encoding="utf-8",
    )
    (repo / "logs" / "discussions" / "TASK-101.md").write_text(
        "VERDICT: APPROVED\nEvidence verified.\n", encoding="utf-8"
    )

    db_path = repo / ".agentkit" / "state.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE events (
            event_id TEXT PRIMARY KEY,
            ts TEXT NOT NULL,
            repo TEXT NOT NULL,
            machine_id TEXT NOT NULL,
            session_id TEXT,
            parent_session_id TEXT,
            runtime TEXT,
            model TEXT,
            agent TEXT,
            parent_agent TEXT,
            task_id TEXT,
            event_type TEXT NOT NULL,
            tool TEXT,
            summary TEXT,
            files_json TEXT,
            result TEXT,
            tokens_estimate INTEGER DEFAULT 0,
            synced INTEGER NOT NULL DEFAULT 0,
            synced_at TEXT,
            tokens_status TEXT,
            cost_usd REAL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO events (
            event_id, ts, repo, machine_id, session_id, runtime, model, agent, task_id,
            event_type, summary, files_json, result, tokens_estimate, tokens_status, cost_usd
        ) VALUES
        ('e1', '2026-12-11T01:00:00Z', ?, 'm1', 's1', 'claude', 'sonnet', 'reviewer', 'TASK-101',
         'review_verdict', 'APPROVED TASK-101', '[]', 'approved', 150, 'recorded', 0.0125),
        ('e2', '2026-12-11T01:01:00Z', ?, 'm1', 's1', 'claude', 'sonnet', 'builder', 'TASK-101',
         'hook_posttooluse', 'PostToolUse Bash', '[]', 'ok', 0, NULL, NULL),
        ('e3', '2026-12-11T01:02:00Z', ?, 'm1', 's2', 'antigravity', 'gemini', 'builder', 'TASK-101',
         'guardrail_blocked', 'Blocked edit to coaching note', '[]', 'blocked', 0, 'unavailable', NULL)
        """,
        (name, name, name),
    )
    conn.commit()
    conn.close()

    (repo / "logs" / "mistakes.jsonl").write_text(
        json.dumps(
            {
                "mistake_id": "m1",
                "ts": "2026-12-11T01:05:00Z",
                "repo": name,
                "agent": "builder",
                "model": "gemini",
                "task": "TASK-101",
                "category": "process-violation",
                "severity": "high",
                "caught_by": "owner",
                "description": "Merged before review",
                "check_added": "waiting-review gate",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return repo


def _seed_jsonl_only_repo(root: Path, name: str) -> Path:
    repo = root / name
    (repo / "logs" / "discussions").mkdir(parents=True)
    (repo / "tasks" / "done").mkdir(parents=True)
    (repo / "tasks" / "done" / "TASK-202.md").write_text(
        "# TASK-202: CLI fallback\n- Risk: Low\n", encoding="utf-8"
    )
    (repo / "logs" / "events.jsonl").write_text(
        json.dumps(
            {
                "event_id": "e-jsonl",
                "ts": "2026-12-11T02:00:00Z",
                "repo": name,
                "agent": "cto",
                "model": "opus",
                "task_id": "TASK-202",
                "event_type": "decision",
                "summary": "Confirmed JSONL fallback",
                "result": "ok",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return repo


def test_readonly_sqlite_refuses_writes(tmp_path: Path) -> None:
    repo = _seed_sqlite_repo(tmp_path, "alpha")
    db_file = repo / ".agentkit" / "state.db"
    before_stat = db_file.stat()

    conn = open_readonly_sqlite(db_file)
    assert conn is not None
    try:
        try:
            conn.execute("DELETE FROM events")
            raise AssertionError("Expected read-only SQLite failure")
        except sqlite3.OperationalError:
            pass
    finally:
        conn.close()

    after_stat = db_file.stat()
    assert before_stat.st_mtime_ns == after_stat.st_mtime_ns


def test_multi_repo_api_hook_filter_scorecard_and_security(tmp_path: Path) -> None:
    repo_a = _seed_sqlite_repo(tmp_path, "alpha")
    repo_b = _seed_jsonl_only_repo(tmp_path, "beta")

    app = create_app([repo_a, repo_b])
    client = TestClient(app)

    # Index and GET-only surface check
    assert client.get("/").status_code == 200
    assert client.post("/api/overview").status_code == 405
    assert client.post("/api/tasks").status_code == 405

    ov = client.get("/api/overview").json()
    assert ov["mode"] == "read-only-local-sqlite"
    assert ov["overview"]["repos_count"] == 2
    assert ov["overview"]["total_events"] == 4
    assert ov["overview"]["action_events"] == 3
    assert ov["overview"]["hook_events"] == 1
    assert ov["overview"]["waiting_owner_tasks"] == 1
    assert ov["overview"]["done_tasks"] == 1
    assert ov["overview"]["guardrail_blocks"] == 1
    assert ov["overview"]["mistakes"] == 1
    assert ov["overview"]["role_attributed_pct"] == 100.0
    assert len(ov["charts"]["timeline"]) >= 1
    assert any(c["category"] == "process-violation" and c["count"] == 1 for c in ov["charts"]["mistake_categories"])
    assert any(s["stage"] == "waiting-owner" and s["count"] == 1 for s in ov["charts"]["pipeline_stages"])

    # Hook noise hidden by default, shown when toggled
    ev_clean = client.get("/api/events").json()
    assert len(ev_clean["events"]) == 3
    assert all(e["event_type"] != "hook_posttooluse" for e in ev_clean["events"])

    ev_all = client.get("/api/events?include_hooks=true").json()
    assert len(ev_all["events"]) == 4

    # Tasks + outcome fields
    tasks = client.get("/api/tasks?repo=alpha").json()["tasks"]
    assert len(tasks) == 1
    assert tasks[0]["expected_outcome"] == "CEO sees all tasks cleanly"
    assert tasks[0]["outcome_result"] == "pending"

    # Reviewer has recorded tokens/cost; builder has NO token data -> must be None ("no data"), not 0/$0
    sc_data = client.get("/api/scorecard").json()
    sc_data = client.get("/api/scorecard").json()
    sc = sc_data["scorecard"]
    reviewer_row = next(r for r in sc if r["agent"] == "reviewer")
    assert reviewer_row["approvals"] == 1
    assert reviewer_row["tokens_recorded"] == 150
    assert reviewer_row["cost_usd"] == 0.0125
    builder_row = next(r for r in sc if r["agent"] == "builder")
    assert builder_row["tokens_recorded"] is None
    assert builder_row["cost_usd"] is None

    # Coaching & path traversal checks
    assert client.get("/api/coaching?repo=alpha&role=builder").status_code == 200
    assert client.get("/api/tech-review?repo=alpha&name=../ecosystem.yaml").status_code == 400

    # Discussion reader + path traversal prevention
    disc = client.get("/api/discussion?repo=alpha&name=TASK-101.md")
    assert disc.status_code == 200
    assert "VERDICT: APPROVED" in disc.json()["content"]

    assert client.get("/api/discussion?repo=alpha&name=../ecosystem.yaml").status_code == 400
    assert client.get("/api/discussion?repo=unknown&name=TASK-101.md").status_code == 404


def test_system_grouping_owner_override_attribution_and_pre_post_split(tmp_path: Path) -> None:
    repo = tmp_path / "sysrepo"
    (repo / "logs").mkdir(parents=True)
    events = [
        {
            "event_id": "pre-1",
            "ts": "2026-12-10T18:00:00Z",
            "agent": "unknown",
            "task_id": "unassigned",
            "event_type": "hook_posttooluse",
            "summary": "PostToolUse",
        },
        {
            "event_id": "post-1",
            "ts": "2026-12-10T22:20:00Z",
            "agent": "orchestrator",
            "task_id": "unassigned",
            "event_type": "hook_posttooluse",
            "summary": "PostToolUse",
        },
        {
            "event_id": "post-2",
            "ts": "2026-12-10T22:25:00Z",
            "agent": "unknown",
            "task_id": "owner-apply-10",
            "event_type": "enforcement_override",
            "summary": "AGENT_ENFORCEMENT_APPROVED=1 used by ravi on scripts/agents/log-event",
        },
    ]
    (repo / "logs" / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    client = TestClient(create_app([repo]))
    ov = client.get("/api/overview").json()["overview"]
    assert ov["attribution"]["pre_fix"]["role_pct"] == 0.0
    assert ov["attribution"]["post_fix"]["role_pct"] == 100.0
    assert ov["has_token_data"] is False
    assert ov["cost_usd"] is None

    sc_data = client.get("/api/scorecard").json()
    sc = sc_data["scorecard"]
    agent_names = {r["agent"] for r in sc}
    sys_names = {r["agent"] for r in sc_data["system_scorecard"]}
    assert "owner" not in agent_names
    assert sc_data["owner_activity"]["agent"] == "owner"
    assert "orchestrator" in sys_names
    assert "orchestrator" not in agent_names


def test_one_card_per_role_health_ring_under_5_and_live_status(tmp_path: Path) -> None:
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 12, 11, 5, 0, 0, tzinfo=timezone.utc)
    repo = tmp_path / "ett_gns"
    (repo / "logs").mkdir(parents=True)
    (repo / "tasks" / "done").mkdir(parents=True)
    (repo / "tasks" / "done" / "T-1.md").write_text("# T-1\n- Owner: IITDeveloper Agent\n", encoding="utf-8")

    events = [
        {"event_id": "w1", "ts": (now - timedelta(minutes=2)).isoformat(), "agent": "reviewer", "model": "sonnet", "session_id": "s-rev", "task_id": "T-1", "event_type": "session_start", "summary": "start"},
        {"event_id": "w2", "ts": (now - timedelta(minutes=1)).isoformat(), "agent": "reviewer", "model": "opus", "session_id": "s-rev", "task_id": "T-1", "event_type": "tool_call", "summary": "check"},
        {"event_id": "st1", "ts": (now - timedelta(minutes=25)).isoformat(), "agent": "tester", "model": "gemini", "session_id": "s-tst", "task_id": "T-1", "event_type": "session_start", "summary": "start"},
    ]
    (repo / "logs" / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    from agentkit_console.reader import build_portfolio_snapshot, resolve_repo_configs
    snap = build_portfolio_snapshot(resolve_repo_configs([repo]), now_ts=now.timestamp())

    # Product name & sellable "not set up"
    assert snap["repos"][0]["name"] == "Sendrin"
    assert snap["repos"][0]["sellable_pct"] is None
    assert snap["repos"][0]["sellable_status"] == "not set up"

    # Task never attributed to git identity "IITDeveloper Agent"
    assert snap["tasks"][0]["owner_agent"] != "IITDeveloper Agent"
    assert snap["tasks"][0]["owner_agent"] in ("tester", "reviewer", "builder")

    # One card per role with 2 models inside reviewer, and < 5 tasks -> health_pct is None
    rev_cards = [r for r in snap["scorecard"] if r["agent"] == "reviewer"]
    assert len(rev_cards) == 1
    assert len(rev_cards[0]["models"]) == 2
    assert rev_cards[0]["status"] == "working"
    assert rev_cards[0]["health_pct"] is None

    # Stale session (>15 min with no stop) -> stale + surfaced in attention + system_meta
    tst = next(r for r in snap["scorecard"] if r["agent"] == "tester")
    assert tst["status"] == "stale"
    assert tst["has_stale_session"] is True
    assert snap["system_meta"]["stale_sessions"] >= 1
    assert any(a["kind"] == "stale_agent" and a["agent"] == "tester" for a in snap["attention"])


def test_registry_add_project_and_default_load(tmp_path: Path, monkeypatch) -> None:
    from agentkit_console.cli import main as cli_main
    from agentkit_console.registry import get_registered_repo_paths, load_registry

    reg_file = tmp_path / "registry.json"
    monkeypatch.setenv("AGENTKIT_REGISTRY_FILE", str(reg_file))

    r1 = tmp_path / "ett_gns"
    r1.mkdir()
    rc = cli_main(["add-project", str(r1), "--product", "Sendrin", "--setup", "Full", "--owner", "Ravi"])
    assert rc == 0

    data = load_registry(reg_file)
    assert len(data["projects"]) == 1
    assert data["projects"][0]["display_name"] == "Sendrin"
    assert data["projects"][0]["profile"] == "full"
    assert get_registered_repo_paths(reg_file) == [r1.resolve()]


def test_merged_git_task_not_shown_as_waiting_owner(tmp_path: Path) -> None:
    import subprocess
    repo = tmp_path / "r"
    (repo / "tasks" / "waiting-owner").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "dev", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "T"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@e.com"], check=True)
    (repo / "tasks" / "waiting-owner" / "TASK-777.md").write_text("# TASK-777: Merged PR\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "feat: finish work (TASK-777)"], check=True)

    client = TestClient(create_app([repo]))
    ov = client.get("/api/overview").json()
    assert ov["overview"]["waiting_owner_tasks"] == 0
    assert ov["overview"]["done_tasks"] == 1
    assert not any(a.get("task_id") == "TASK-777" for a in ov["attention"])


def test_owner_name_in_ecosystem_yaml_not_mistaken_for_project_name(tmp_path: Path) -> None:
    repo = tmp_path / "ett_gns"
    (repo / "tasks" / "backlog").mkdir(parents=True)
    (repo / "ecosystem.yaml").write_text(
        "owner:\n  github_user: ravikant1918\n  name: Ravi Kant Yadav\n",
        encoding="utf-8",
    )
    (repo / "tasks" / "backlog" / "TASK-1.md").write_text(
        "# TASK-1: Sample\n- **Risk**: Med\n- **Owner**: architect\n",
        encoding="utf-8",
    )
    client = TestClient(create_app([repo]))
    ov = client.get("/api/overview").json()
    assert ov["repos"][0]["name"] == "Sendrin"
    tasks = client.get("/api/tasks").json()["tasks"]
    assert tasks[0]["owner_agent"] == "architect"


def test_real_workspace_repos_load_cleanly_without_mutation() -> None:
    real_repos = [
        Path("/Users/ravi/Projects/ett_gns"),
        Path("/Users/ravi/Projects/agentkit"),
    ]
    if not all(p.is_dir() for p in real_repos):
        return
    app = create_app(real_repos)
    client = TestClient(app)
    res = client.get("/api/overview")
    assert res.status_code == 200
    data = res.json()
    assert data["overview"]["repos_count"] == 2
    assert data["overview"]["total_events"] >= 1


def _git_init(repo: Path) -> None:
    import subprocess
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)


def test_last_fetch_at_ignores_empty_and_takes_newest_worktree(tmp_path: Path) -> None:
    repo = tmp_path / "r"
    _git_init(repo)
    assert _last_fetch_at(repo) is None

    main = repo / ".git" / "FETCH_HEAD"
    main.write_text("")  # what a failed fetch leaves behind
    assert _last_fetch_at(repo) is None

    main.write_text("abc\n")
    os.utime(main, (1_000_000, 1_000_000))
    wt = repo / ".git" / "worktrees" / "t1" / "FETCH_HEAD"
    wt.parent.mkdir(parents=True)
    wt.write_text("abc\n")
    os.utime(wt, (2_000_000, 2_000_000))
    assert _last_fetch_at(repo).startswith("1970-01-24")


def test_last_fetch_at_without_git_is_none(tmp_path: Path) -> None:
    assert _last_fetch_at(tmp_path) is None


def test_overview_carries_data_age(tmp_path: Path) -> None:
    repo = tmp_path / "r"
    _git_init(repo)
    (repo / "tasks" / "waiting-owner").mkdir(parents=True)
    (repo / "tasks" / "waiting-owner" / "TASK-5.md").write_text("# TASK-5: x\n", encoding="utf-8")
    (repo / ".git" / "FETCH_HEAD").write_text("abc\n")

    ov = TestClient(create_app([repo])).get("/api/overview").json()
    assert ov["repos"][0]["data_age_label"] == "1m"
    item = next(a for a in ov["attention"] if a.get("task_id") == "TASK-5")
    assert item["data_age_label"] == "1m"
    assert item["last_fetch_at"] == ov["repos"][0]["last_fetch_at"]


@pytest.mark.parametrize(("body", "remote", "pr_url"), [
    ("see https://github.com/o/r/pull/7 and PR #9", True, "https://github.com/o/r/pull/7"),
    ("opened PR #9", True, "https://github.com/o/r/pull/9"),
    ("no record", True, ""),
    ("no record", False, ""),
])
def test_pr_links(tmp_path: Path, body: str, remote: bool, pr_url: str) -> None:
    import subprocess
    repo = tmp_path / "r"
    _git_init(repo)
    if remote:
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/o/r.git"], check=True)
    (repo / "tasks" / "waiting-owner").mkdir(parents=True)
    (repo / "tasks" / "waiting-owner" / "TASK-5.md").write_text(f"# TASK-5: x\n\n{body}\n", encoding="utf-8")

    client = TestClient(create_app([repo]))
    task = client.get("/api/tasks").json()["tasks"][0]
    assert task["pr_url"] == pr_url
    assert "pr_search_url" not in task
    item = next(a for a in client.get("/api/overview").json()["attention"] if a.get("task_id") == "TASK-5")
    assert item["pr_url"] == pr_url
    assert "pr_search_url" not in item


def test_last_fetch_at_ignores_an_enclosing_repo(tmp_path: Path) -> None:
    outer = tmp_path / "outer"
    _git_init(outer)
    (outer / ".git" / "FETCH_HEAD").write_text("abc\n")
    plain = outer / "sub" / "plain"
    plain.mkdir(parents=True)
    assert _last_fetch_at(plain) is None


@pytest.mark.parametrize(("task_body", "discussion", "pr_url"), [
    ("opened PR #9", "background: https://github.com/x/y/pull/1234", "https://github.com/o/r/pull/9"),
    ("", "see https://github.com/x/y/pull/1234, ours is PR #9", "https://github.com/o/r/pull/9"),
    ("", "see https://github.com/x/y/pull/1 then https://github.com/o/r/pull/2", "https://github.com/o/r/pull/2"),
    ("work is in https://github.com/x/y/pull/3", "", "https://github.com/x/y/pull/3"),
])
def test_review_prefers_this_repos_pr(tmp_path: Path, task_body: str, discussion: str, pr_url: str) -> None:
    import subprocess
    repo = tmp_path / "r"
    _git_init(repo)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/o/r.git"], check=True)
    (repo / "tasks" / "waiting-owner").mkdir(parents=True)
    (repo / "logs" / "discussions").mkdir(parents=True)
    (repo / "tasks" / "waiting-owner" / "TASK-5.md").write_text(f"# TASK-5: x\n\n{task_body}\n", encoding="utf-8")
    (repo / "logs" / "discussions" / "TASK-5.md").write_text(f"{discussion}\n", encoding="utf-8")
    task = TestClient(create_app([repo])).get("/api/tasks").json()["tasks"][0]
    assert task["pr_url"] == pr_url
