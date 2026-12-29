"""Receiving-agent registration: no central Jira/Sheets connections or service credentials."""
import httpx
from fastapi.testclient import TestClient

from agentkit_console.app import create_app
from agentkit_console.auth import COOKIE_NAME, IAMConfig, sign_session
from agentkit_console.hq import HQConfig, HQConnector
from agentkit_console.store import ConsoleStore, DEFAULT_ORG_ID
from test_hq_integration import payload

CAP = {"X-HQ-Capability": "agent-registration-v1"}

def setup(tmp_path):
    store = ConsoleStore(f"sqlite:///{tmp_path/'route.db'}")
    iam = IAMConfig("https://iam.example.test","client","secret","https://console.example.test/auth/callback","secret",
                    frozenset({"founder@example.test","admin@example.test"}),frozenset())
    cfg = HQConfig(DEFAULT_ORG_ID,"founder@example.test","","","","","",
                   owners={"Developer":"dev@example.test"}, registration_mode="agent")
    def forbidden(request):
        raise AssertionError("Agent mode must never call central Jira/Sheets")
    app = create_app(store=store,iam_config=iam,hq_connector=HQConnector(cfg,httpx.Client(transport=httpx.MockTransport(forbidden))))
    founder = TestClient(app)
    founder.cookies.set(COOKIE_NAME,sign_session({"sub":"founder","email":"founder@example.test","role":"owner"},iam.session_secret))
    admin = TestClient(app)
    admin.cookies.set(COOKIE_NAME,sign_session({"sub":"admin","email":"admin@example.test","role":"owner"},iam.session_secret))
    assert founder.post("/api/projects",json={"repo_id":"demo","display_name":"Demo"}).status_code==200
    def worker(developer, capable=True, role="member"):
        tok,_=store.create_token("demo", developer,role=role,org_id=DEFAULT_ORG_ID)
        return TestClient(app,headers={"Authorization":f"Bearer {tok}",**(CAP if capable else {})})
    return founder, admin, worker, store

def submit(founder, placement="current", sprint="", id="11111111-1111-4111-8111-111111111111"):
    p=payload(id,placement,sprint)
    r=founder.post("/api/inbox",json=p)
    assert r.status_code==200,r.text
    return r.json()["item"],p

def evidence(lease,placement="current",sprint="10",state="registered",ready=True,verified=True):
    return {"lease_id":lease,"jira_key":"DEMO-1","task_id":"T-01","placement":placement,"sprint_id":sprint,
            "registration_status":state,"ready":ready,"verified":verified}

def test_routing_scoped_lease_legacy_and_claim(tmp_path):
    founder,admin,worker,store=setup(tmp_path)
    assert founder.get("/api/hq/intake-options").json()=={"enabled":True,"registration_mode":"agent","sprints":[],"owners":["Developer"]}
    assert admin.get("/api/hq/intake-options").status_code==403
    assert admin.post("/api/inbox",json=payload()).status_code==403
    assert admin.post("/api/tokens",json={"repo_id":"demo","developer_id":"dev@example.test"}).status_code==403
    current,p=submit(founder)
    iid=current["inbox_id"]
    path=f"/api/v1/inbox/{iid}"
    assert current["status"]=="needs_info" and current["hq_registration"]["dispatch_allowed"] is False
    assert founder.post("/api/inbox",json=p).json()["item"]["inbox_id"]==iid
    assert len(founder.get("/api/inbox").json()["items"])==1
    p["title"]="different"
    assert founder.post("/api/inbox",json=p).status_code==409
    agent=worker("dev@example.test"); other=worker("other@example.test"); legacy=worker("dev@example.test",False)
    readonly=worker("dev@example.test",role="readonly")
    assert readonly.get("/api/v1/inbox/registration").status_code==403
    assert legacy.get("/api/v1/inbox/registration").status_code==409
    assert legacy.get("/api/v1/inbox?status=needs_info").json()["items"]==[]
    assert other.get("/api/v1/inbox/registration").json()["items"]==[]
    assert other.post(path+"/registration/claim").status_code==404
    assert agent.get("/api/v1/inbox").json()["items"]==[]
    assert agent.post(path+"/claim").status_code==409
    pending=agent.get("/api/v1/inbox/registration").json()["items"][0]
    assert pending["hq_registration"]["request_id"]==iid
    issued=agent.post(path+"/registration/claim")
    assert issued.status_code==200,issued.text
    lease=issued.json()["lease_id"]
    assert "lease_digest" not in issued.json()["item"]["hq_registration"]
    assert agent.post(path+"/registration/claim").status_code==409
    another,_=submit(founder,id="33333333-1111-4111-8111-111111111111")
    otherpath="/api/v1/inbox/"+another["inbox_id"]
    assert agent.post(otherpath+"/registration/claim").status_code==409
    assert founder.post(f"/api/inbox/{iid}/requeue",json={}).status_code==409
    assert worker("dev@example.test").post(path+"/registration/report",json=evidence(lease)).status_code==409
    assert agent.post(path+"/registration/report",json=evidence("wrong")).status_code==409
    assert agent.post(path+"/registration/report",json=evidence(lease,verified=False)).status_code==400
    reported=agent.post(path+"/registration/report",json=evidence(lease))
    assert reported.status_code==200,reported.text
    registered=reported.json()["item"]
    assert registered["status"]=="needs_info"
    assert registered["hq_registration"]["evidence_source"]=="receiving_agent"
    assert legacy.get("/api/v1/inbox").json()["items"]==[]
    assert legacy.post(path+"/claim").status_code==409
    assert other.post(path+"/claim").status_code==409
    assert agent.get("/api/v1/inbox").json()["items"][0]["status"]=="queued"
    # Original request ID can be retried even after current sprint ID resolves.
    p["title"]="Synthetic task"
    assert founder.post("/api/inbox",json=p).json()["item"]["inbox_id"]==iid
    claim=agent.post(path+"/claim")
    assert claim.status_code==200,claim.text
    assert claim.json()["item"]["hq_registration"]["dispatch_allowed"] is True
    assert agent.post(path+"/claim").status_code==409
    duplicate,_=submit(founder,id="22222222-1111-4111-8111-111111111111")
    otherpath="/api/v1/inbox/"+duplicate["inbox_id"]
    otherlease=agent.post(otherpath+"/registration/claim").json()["lease_id"]
    assert agent.post(otherpath+"/registration/report",json=evidence(otherlease)).status_code==409
    assert agent.post(otherpath+"/claim").status_code==409
    assert other.get("/api/v1/inbox?status=in_progress").json()["items"]==[]
    assert legacy.get("/api/v1/inbox?status=in_progress").json()["items"]==[]
    assert legacy.post(path+"/status",json={"status":"done"}).status_code==403
    assert agent.post(path+"/status",json={"status":"in_progress","note":"synthetic"}).json()["item"]["hq_feedback_status"]=="receiving_agent_responsible"
    assert agent.post(path+"/status",json={"status":"queued"}).status_code==403
    store.close()

def test_parked_and_failed(tmp_path):
    founder,admin,worker,store=setup(tmp_path)
    agent=worker("dev@example.test")
    for n,(placement,sprint,ready,state) in enumerate([("backlog","",True,"registered"),
            ("future","20",True,"registered"),("current","10",False,"registered"),("current","10",False,"failed")]):
        item,p=submit(founder,placement,sprint,f"{n:08d}-1111-4111-8111-111111111111")
        path="/api/v1/inbox/"+item["inbox_id"]
        lease=agent.post(path+"/registration/claim").json()["lease_id"]
        proof=evidence(lease,placement,sprint,state,ready,state=="registered")
        proof.update(jira_key=f"DEMO-{n+1}",task_id=f"T-{n+1}")
        r=agent.post(path+"/registration/report",json=proof)
        assert r.status_code==200,r.text
        assert r.json()["item"]["hq_registration"]["dispatch_allowed"] is False
        assert agent.post(path+"/claim").status_code==409
        assert agent.get("/api/v1/inbox").json()["items"]==[]
        assert founder.post(f"/api/inbox/{item['inbox_id']}/requeue",json={}).json()["item"]["hq_registration"]["registration_status"]=="pending"
        retry=agent.post(path+"/registration/claim")
        assert retry.status_code==200
        failed=evidence(retry.json()["lease_id"],placement,sprint,"failed",False,False)
        failed.update(jira_key=proof["jira_key"],task_id=proof["task_id"])
        assert agent.post(path+"/registration/report",json=failed).status_code==200
    store.close()

def test_env_agent_mode_needs_no_service_credentials(monkeypatch):
    for name in ("HQ_JIRA_USER","HQ_JIRA_API_TOKEN","HQ_JIRA_URL","HQ_JIRA_PROJECT","HQ_JIRA_BOARD_ID","HQ_GOOGLE_ACCESS_TOKEN","HQ_SHEET_ID"):
        monkeypatch.delenv(name,raising=False)
    monkeypatch.setenv("HQ_REGISTRATION_MODE","agent")
    monkeypatch.setenv("HQ_WORKSPACE_ID","synthetic")
    monkeypatch.setenv("HQ_FOUNDER_EMAIL","founder@example.test")
    monkeypatch.setenv("HQ_AGENT_OWNERS_JSON",'{"Developer":"dev@example.test"}')
    assert HQConfig.from_env().registration_mode=="agent"

def test_existing_route_cannot_fallback_when_mode_disabled(tmp_path, monkeypatch):
    founder,admin,worker,store=setup(tmp_path)
    item,_=submit(founder)
    old_worker=worker("dev@example.test")
    path="/api/v1/inbox/"+item["inbox_id"]
    lease=old_worker.post(path+"/registration/claim").json()["lease_id"]
    assert old_worker.post(path+"/registration/report",json=evidence(lease)).status_code==200
    monkeypatch.delenv("HQ_WORKSPACE_ID",raising=False)
    monkeypatch.delenv("HQ_REGISTRATION_MODE",raising=False)
    iam=IAMConfig("https://iam.example.test","client","secret","https://console.example.test/auth/callback","secret",
                    frozenset({"founder@example.test"}),frozenset())
    disabled=create_app(store=store,iam_config=iam)
    agent=TestClient(disabled,headers={"Authorization":old_worker.headers["Authorization"],**CAP})
    assert agent.get("/api/v1/inbox/registration").status_code==409
    assert agent.get("/api/v1/inbox?status=needs_info").json()["items"]==[]
    assert agent.post(path+"/claim").status_code==409
    assert agent.post(path+"/status",json={"status":"queued"}).status_code==409
    store.close()

def test_missing_owner_mapping_refuses_start(monkeypatch):
    import pytest
    monkeypatch.setenv("HQ_WORKSPACE_ID","synthetic")
    monkeypatch.setenv("HQ_FOUNDER_EMAIL","founder@example.test")
    monkeypatch.setenv("HQ_REGISTRATION_MODE","agent")
    monkeypatch.delenv("HQ_AGENT_OWNERS_JSON",raising=False)
    with pytest.raises(RuntimeError):
        HQConfig.from_env()

def test_workspace_lock_atomic_between_store_connections_and_expiry(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    db=f"sqlite:///{tmp_path/'concurrent.db'}"
    first,second=ConsoleStore(db),ConsoleStore(db)
    barrier=threading.Barrier(2)
    def attempt(store,holder):
        barrier.wait()
        return store.hq_lock("synthetic",holder)
    with ThreadPoolExecutor(max_workers=2) as executor:
        replies=[executor.submit(attempt,store,holder) for store,holder in [(first,"one"),(second,"two")]]
        winners=[x.result() for x in replies]
    assert winners.count(True)==1
    winner="one" if winners[0] else "two"
    loser="two" if winner=="one" else "one"
    assert first.hq_lock_owned("synthetic",winner)
    assert not second.hq_lock_owned("synthetic",loser)
    first._exec("UPDATE hq_registration_locks SET until_ts=? WHERE org_id=?",("2000-01-01T00:00:00+00:00","synthetic"))
    assert second.hq_lock("synthetic",loser)
    first.hq_unlock("synthetic",winner)
    assert second.hq_lock_owned("synthetic",loser)
    first.close();second.close()

def test_receipt_replay_partial_identity_and_rebind_are_fail_closed(tmp_path):
    founder,admin,worker,store=setup(tmp_path)
    a=worker("dev@example.test")
    item,_=submit(founder,id="88999999-1111-4111-8111-111111111111")
    iid=item["inbox_id"]
    path=f"/api/v1/inbox/{iid}/registration"
    lease=a.post(path+"/claim").json()["lease_id"]
    partial=evidence(lease,sprint="10",state="failed",ready=False,verified=False)
    partial.pop("task_id")
    first=a.post(path+"/report",json=partial)
    assert first.status_code==200,first.text
    assert first.json()["item"]["hq_registration"]["jira_key"]=="DEMO-1"
    assert not first.json()["item"]["hq_registration"]["dispatch_allowed"]
    event_count=len(store.list_inbox_events(iid,org_id=DEFAULT_ORG_ID))
    replay=a.post(path+"/report",json=partial)
    assert replay.status_code==200,replay.text
    assert len(store.list_inbox_events(iid,org_id=DEFAULT_ORG_ID))==event_count
    assert "last_report" not in str(replay.json())
    assert worker("dev@example.test").post(path+"/report",json=partial).status_code==409
    assert a.post(path+"/report",json={**partial,"jira_key":"DEMO-2"}).status_code==409

    # A new request may not reserve a Jira ID already reported on a failed receipt.
    other,_=submit(founder,id="88999998-1111-4111-8111-111111111111")
    op=f"/api/v1/inbox/{other['inbox_id']}/registration"
    ol=a.post(op+"/claim").json()["lease_id"]
    assert a.post(op+"/report",json={**partial,"lease_id":ol}).status_code==409
    assert a.post(op+"/report",json={**partial,"lease_id":ol,"jira_key":"DEMO-2"}).status_code==200
    # Retry retains partial Jira ID; changed evidence cannot rebind it.
    assert founder.post(f"/api/inbox/{iid}/requeue",json={}).status_code==200
    assert a.post(path+"/report",json=partial).status_code==409
    newlease=a.post(path+"/claim").json()["lease_id"]
    assert a.post(path+"/report",json={**evidence(newlease),"jira_key":"DEMO-3"}).status_code==409
    complete=evidence(newlease)
    result=a.post(path+"/report",json=complete)
    assert result.status_code==200,result.text
    assert result.json()["item"]["hq_registration"]["task_id"]=="T-01"
    assert a.post(path+"/report",json=complete).status_code==200
    # A failed retry omitting known IDs cannot free either ID.
    assert founder.post(f"/api/inbox/{iid}/requeue",json={}).status_code==200
    faillease=a.post(path+"/claim").json()["lease_id"]
    fail={"lease_id":faillease,"registration_status":"failed","placement":"current","sprint_id":"","ready":False,"verified":False}
    r=a.post(path+"/report",json=fail)
    assert r.status_code==200,r.text
    assert (r.json()["item"]["hq_registration"]["jira_key"],r.json()["item"]["hq_registration"]["task_id"])==("DEMO-1","T-01")
    assert founder.post(f"/api/inbox/{iid}/requeue",json={}).status_code==200
    retry=a.post(path+"/claim").json()["lease_id"]
    assert a.post(path+"/report",json={**evidence(retry),"task_id":"T-99"}).status_code==409
    assert a.post(path+"/report",json=evidence(retry)).status_code==200
    store.close()

def test_registration_report_malformed_json_and_unhashable_status_400(tmp_path):
    founder,admin,worker,store=setup(tmp_path)
    a=worker("dev@example.test")
    item,_=submit(founder)
    path=f"/api/v1/inbox/{item['inbox_id']}/registration"
    lease=a.post(path+"/claim").json()["lease_id"]
    for data in ("{","[]","null","\udcff"):
        if data=="\udcff":
            result=a.post(path+"/report",content=b"\xff",headers={"Content-Type":"application/json"})
        else:
            result=a.post(path+"/report",content=data,headers={"Content-Type":"application/json"})
        assert result.status_code==400,result.text
    assert a.post(path+"/report",json={**evidence(lease),"registration_status":[]}).status_code==400
    assert a.post(path+"/report",json={**evidence(lease),"registration_status":{}}).status_code==400
    assert a.post(path+"/report",json={**evidence(lease),"unexpected":"value"}).status_code==400
    assert a.post(path+"/report",json=evidence(lease)).status_code==200
    store.close()
