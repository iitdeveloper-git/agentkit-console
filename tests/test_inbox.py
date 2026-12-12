"""Tests for CEO Feature Inbox Queue: UI creation, atomic agent claim, PM rejection with reason, and done with note."""

from __future__ import annotations

from unittest import mock

from fastapi.testclient import TestClient

from agentkit_console.app import create_app
from agentkit_console.auth import COOKIE_NAME, IAMConfig, sign_session
from agentkit_console.store import ConsoleStore


def test_ceo_inbox_queue_claim_reject_and_done(tmp_path) -> None:
    store = ConsoleStore(f"sqlite:///{tmp_path / 'inbox.db'}")
    iam = IAMConfig("https://auth.iitdeveloper.com/realms/iitd", "c", "s", "https://agentkit.iitdeveloper.com/auth/callback", "sec", frozenset({"ceo@acme.io"}), frozenset())
    app = create_app(store=store, iam_config=iam)
    ceo = TestClient(app)
    ceo.cookies.set(COOKIE_NAME, sign_session({"sub": "u1", "email": "ceo@acme.io", "name": "CEO", "role": "owner"}, iam.session_secret))

    p_resp = ceo.post("/api/projects", json={"repo_id": "sendrin", "display_name": "Sendrin"}).json()
    tok1 = p_resp["ingest_token"]
    tok2, _ = store.create_token("sendrin", "dev2", role="member", org_id="org_iitdeveloper")

    # 1. CEO posts two requirements to the Inbox Queue
    r1 = ceo.post("/api/inbox", json={"repo_id": "sendrin", "title": "Add rate limit", "requirement": "Limit API to 100 rpm", "priority": "high"})
    r2 = ceo.post("/api/inbox", json={"repo_id": "sendrin", "title": "Add dark mode", "requirement": "Dark theme toggle"})
    assert r1.status_code == 200 and r2.status_code == 200
    id1 = r1.json()["item"]["inbox_id"]
    id2 = r2.json()["item"]["inbox_id"]

    # 2. Running AgentKit session polls /api/v1/inbox with scoped token
    agent = TestClient(app)
    listed = agent.get("/api/v1/inbox", headers={"Authorization": f"Bearer {tok1}"})
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 2

    # 3. Atomic claim: agent1 claims id1 -> agent2 gets 409 Conflict
    c1 = agent.post(f"/api/v1/inbox/{id1}/claim", headers={"Authorization": f"Bearer {tok1}"})
    assert c1.status_code == 200
    assert c1.json()["item"]["status"] == "in_progress"
    assert c1.json()["item"]["claimed_by"] == "ceo@acme.io"

    c_dup = agent.post(f"/api/v1/inbox/{id1}/claim", headers={"Authorization": f"Bearer {tok2}"})
    assert c_dup.status_code == 409

    # 4. Agent marks id1 as done with completion note
    with mock.patch("agentkit_console.app.send_via_sendrin", return_value=True):
        done = agent.post(
            f"/api/v1/inbox/{id1}/status",
            json={"status": "done", "role": "builder", "note": "Merged in PR #75"},
            headers={"Authorization": f"Bearer {tok1}"},
        )
    assert done.status_code == 200
    assert done.json()["item"]["status"] == "done"
    assert done.json()["item"]["status_note"] == "Merged in PR #75"

    # 5. PM rejects id2 (must include reason!)
    bad_rej = agent.post(f"/api/v1/inbox/{id2}/status", json={"status": "rejected", "role": "product-manager"}, headers={"Authorization": f"Bearer {tok2}"})
    assert bad_rej.status_code == 400
    with mock.patch("agentkit_console.app.send_via_sendrin", return_value=True):
        rej = agent.post(
            f"/api/v1/inbox/{id2}/status",
            json={"status": "rejected", "role": "product-manager", "reason": "Duplicate of TASK-012"},
            headers={"Authorization": f"Bearer {tok2}"},
        )
    assert rej.status_code == 200
    assert rej.json()["item"]["status"] == "rejected"
    assert rej.json()["item"]["status_note"] == "Duplicate of TASK-012"
    assert rej.json()["item"]["updated_by_role"] == "product-manager"

    # 6. CEO sees all statuses + notes + history in UI, and can requeue a claimed item
    all_items = {it["inbox_id"]: it for it in ceo.get("/api/inbox").json()["items"]}
    assert all_items[id1]["status"] == "done"
    assert all_items[id2]["status"] == "rejected"
    evs = ceo.get(f"/api/inbox/{id1}/events").json()["events"]
    assert [e["to_status"] for e in evs] == ["queued", "in_progress", "done"]

    req_res = ceo.post(f"/api/inbox/{id1}/requeue")
    assert req_res.status_code == 200
    assert req_res.json()["item"]["status"] == "queued"
    assert req_res.json()["item"]["claimed_by"] == ""
    store.close()
