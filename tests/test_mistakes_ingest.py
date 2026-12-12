"""Mistakes on POST /api/v1/ingest: validation, scoping, idempotency, display."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agentkit_console.app import create_app
from agentkit_console.auth import IAMConfig
from agentkit_console.ingest import MAX_BATCH_MISTAKES, validate_ingest_payload, validate_mistakes
from agentkit_console.store import ConsoleStore


def mistake(i: str = "m1", **over):
    base = {"mistake_id": i, "ts": "2026-12-12T10:00:00Z", "agent": "builder", "model": "opus", "task": "T-1",
            "category": "wrong-contract", "severity": "high", "caught_by": "reviewer", "description": "bad signature",
            "check_added": "pending-cto-triage", "files": ["a.py"]}
    base.update(over)
    return base


@pytest.fixture()
def env(tmp_path):
    store = ConsoleStore(f"sqlite:///{tmp_path / 'c.db'}")
    app = create_app(store=store, iam_config=IAMConfig("", "", "", "", "sec", frozenset(), frozenset()))
    yield store, TestClient(app)
    store.close()


def post(client, raw, body):
    return client.post("/api/v1/ingest", json=body, headers={"Authorization": f"Bearer {raw}"})


def test_validate_accepts_a_good_mistake_and_absent_list() -> None:
    assert validate_mistakes({"events": [], "mistakes": [mistake()]})[0]["mistake_id"] == "m1"
    assert validate_mistakes({"events": []}) == []


@pytest.mark.parametrize("bad", [
    mistake(mistake_id=""), mistake(category=""), mistake(ts=""), mistake(category="made-up"),
    mistake(severity="urgent"), mistake(description="x" * 2001),
])
def test_validate_rejects_bad_mistakes(bad) -> None:
    with pytest.raises(ValueError):
        validate_mistakes({"mistakes": [bad]})


def test_validate_rejects_too_many_and_non_list() -> None:
    with pytest.raises(ValueError):
        validate_mistakes({"mistakes": [mistake(str(i)) for i in range(MAX_BATCH_MISTAKES + 1)]})
    with pytest.raises(ValueError):
        validate_mistakes({"mistakes": "nope"})


def test_mistakes_only_payload_is_valid_for_events_validation() -> None:
    assert validate_ingest_payload({"mistakes": [mistake()]}) == []


def test_ingest_stores_scoped_to_the_token_and_ignores_payload_identity(env) -> None:
    store, client = env
    raw, rec = store.create_token("repo-a", "dev1")
    res = post(client, raw, {"mistakes": [mistake(repo="spoofed", org_id="spoofed")]})
    assert res.status_code == 200, res.text
    assert res.json()["mistakes_accepted"] == 1
    rows = store.list_mistakes(org_id=rec["org_id"], repo_id=rec["repo_id"])
    assert [r["mistake_id"] for r in rows] == ["m1"]
    assert store.list_mistakes(org_id="other-org", repo_id=rec["repo_id"]) == []


def test_other_repos_token_cannot_see_or_overwrite(env) -> None:
    store, client = env
    raw_a, rec_a = store.create_token("repo-a", "dev1")
    raw_b, rec_b = store.create_token("repo-b", "dev2")
    post(client, raw_a, {"mistakes": [mistake("same", description="from A")]})
    post(client, raw_b, {"mistakes": [mistake("same", description="from B")]})
    a = store.list_mistakes(org_id=rec_a["org_id"], repo_id=rec_a["repo_id"])
    b = store.list_mistakes(org_id=rec_b["org_id"], repo_id=rec_b["repo_id"])
    assert (a[0]["description"], b[0]["description"]) == ("from A", "from B")


def test_resending_the_same_id_stores_one_row_and_still_confirms(env) -> None:
    store, client = env
    raw, rec = store.create_token("repo-a", "dev1")
    first = post(client, raw, {"mistakes": [mistake()]}).json()
    second = post(client, raw, {"mistakes": [mistake()]}).json()
    assert (first["mistakes_accepted"], second["mistakes_accepted"]) == (1, 1)
    assert len(store.list_mistakes(org_id=rec["org_id"], repo_id=rec["repo_id"])) == 1


def test_a_bad_item_rejects_everything_and_stores_nothing(env) -> None:
    store, client = env
    raw, rec = store.create_token("repo-a", "dev1")
    res = post(client, raw, {"events": [{"event_id": "e1", "event_type": "tool_call"}],
                             "mistakes": [mistake("ok"), mistake("bad", category="made-up")]})
    assert res.status_code == 400
    assert store.list_mistakes(org_id=rec["org_id"], repo_id=rec["repo_id"]) == []


def test_events_and_mistakes_together_and_response_keeps_old_fields(env) -> None:
    store, client = env
    raw, _ = store.create_token("repo-a", "dev1")
    body = post(client, raw, {"events": [{"event_id": "e1", "event_type": "tool_call"}], "mistakes": [mistake()]}).json()
    assert body["status"] == "ok" and body["inserted"] == 1 and body["mistakes_accepted"] == 1


def test_events_only_request_reports_zero_mistakes(env) -> None:
    store, client = env
    raw, _ = store.create_token("repo-a", "dev1")
    body = post(client, raw, {"events": [{"event_id": "e1", "event_type": "tool_call"}]}).json()
    assert body["mistakes_accepted"] == 0


def snapshot(store, org_id, **kw):
    return store.build_server_snapshot(org_id=org_id, **kw)


def test_snapshot_shows_counts_per_agent_overview_and_categories(env) -> None:
    store, client = env
    raw, rec = store.create_token("repo-a", "dev1")
    post(client, raw, {"events": [{"event_id": "e1", "event_type": "tool_call", "agent": "builder"}],
                       "mistakes": [mistake("m1"), mistake("m2", category="regression", severity="low"),
                                    mistake("m3", agent="tester")]})
    snap = snapshot(store, rec["org_id"])
    by = {r["agent"]: r for r in snap["scorecard"]}
    assert by["builder"]["mistakes"] == 2
    assert by["tester"]["mistakes"] == 1  # an agent with mistakes but no events still appears
    assert snap["overview"]["mistakes"] == 3
    assert {c["category"]: c["count"] for c in snap["charts"]["mistake_categories"]} == {"wrong-contract": 2, "regression": 1}
    assert {m["mistake_id"] for m in snap["mistakes"]} == {"m1", "m2", "m3"}
    assert snap["mistakes"][0]["task_id"] and "repo_id" in snap["mistakes"][0]


def test_snapshot_is_scoped_by_org_and_repo_filter(env) -> None:
    store, client = env
    raw_a, rec_a = store.create_token("repo-a", "dev1")
    raw_b, rec_b = store.create_token("repo-b", "dev2")
    post(client, raw_a, {"mistakes": [mistake("a1")]})
    post(client, raw_b, {"mistakes": [mistake("b1"), mistake("b2")]})
    assert snapshot(store, rec_a["org_id"], repo_filter="repo-a")["overview"]["mistakes"] == 1
    assert snapshot(store, rec_a["org_id"], repo_filter="repo-b")["overview"]["mistakes"] == 2
    assert snapshot(store, "another-org")["overview"]["mistakes"] == 0


def test_snapshot_with_no_mistakes_is_still_zero(env) -> None:
    store, client = env
    raw, rec = store.create_token("repo-a", "dev1")
    post(client, raw, {"events": [{"event_id": "e1", "event_type": "tool_call", "agent": "builder"}]})
    snap = snapshot(store, rec["org_id"])
    assert snap["overview"]["mistakes"] == 0 and snap["mistakes"] == []
    assert snap["scorecard"][0]["mistakes"] == 0
