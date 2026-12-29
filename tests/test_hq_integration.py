"""No live services; mocked Jira and Sheets with real Console HTTP routes."""
from __future__ import annotations

from datetime import date
import json
import re

import httpx
from fastapi.testclient import TestClient

from agentkit_console.app import create_app
from agentkit_console.auth import COOKIE_NAME, IAMConfig, sign_session
from agentkit_console.hq import HQConfig, HQConnector
from agentkit_console.store import ConsoleStore, DEFAULT_ORG_ID


class External:
    def __init__(self):
        self.headers = ["Task ID","Task","Department","Product or client","Owner","Priority","Status",
                        "Can it start?","Assigned","Finished when","Tracked in","Issue or PR link",
                        "Founder approval","Sprint (Monday)","Notes","Actual hours"]
        self.rows = [[None]*len(self.headers) for _ in range(8)]
        for row in self.rows:
            row[7] = '=IF(A1="","","Ready")'
            row[15] = '=1'
        self.issues = {}
        self.placements = {}
        self.properties = {}
        self.create_count = 0
        self.sheet_writes = 0
        self.active = "10"
        self.create_uncertain = False
        self.sheet_uncertain = False
        self.sheet_denied = False
        self.jira_denied = False
        self.sprint_date = "2026-12-28"

    def handle(self, r: httpx.Request):
        p, method = r.url.path, r.method
        q = dict(r.url.params)
        def reply(data=None, status=200):
            return httpx.Response(status, json=data if data is not None else {})
        if r.url.host == "jira.example.test":
            if self.jira_denied:
                return reply({}, 403)
            assert r.headers["authorization"].startswith("Basic ")
            if p.endswith("/board/1/sprint"):
                return reply({"values":[{"id":10,"name":"Active","state":"active" if self.active=="10" else "closed","startDate":self.sprint_date},
                                        {"id":20,"name":"Future","state":"future","startDate":"2027-01-04"}],"isLast":True})
            if p.endswith("/search/jql"):
                label = re.findall(r'labels = "([^"]+)"', q["jql"])[0]
                return reply({"issues":[{"key":k} for k,v in self.issues.items() if label in v["fields"]["labels"]]})
            if p == "/rest/api/3/issue" and method=="POST":
                self.create_count += 1
                key = f"DEMO-{self.create_count}"
                fields = json.loads(r.content)["fields"]
                fields["status"]={"statusCategory":{"key":"new"}}
                self.issues[key]={"key":key,"fields":fields}
                if self.create_uncertain:
                    self.create_uncertain=False
                    return reply({},503)
                return reply({"key":key},201)
            if p.endswith("/properties/agentkit-console") and method=="PUT":
                key=p.split("/")[-3]
                self.properties[key]=json.loads(r.content)
                return reply()
            if p.startswith("/rest/api/3/issue/"):
                return reply(self.issues[p.split("/")[-1]])
            if (m := re.search(r"/sprint/(\d+)/issue",p)):
                if method=="POST":
                    for key in json.loads(r.content)["issues"]:
                        self.placements[key]=m.group(1)
                    return reply()
                key=re.findall(r'key = "([^"]+)"',q["jql"])[0]
                return reply({"issues":[{"key":key}] if self.placements.get(key)==m.group(1) else []})
            if p.endswith("/backlog/issue") and method=="POST":
                for key in json.loads(r.content)["issues"]:
                    self.placements[key]="backlog"
                return reply()
            if p.endswith("/board/1/backlog"):
                key=re.findall(r'key = "([^"]+)"',q["jql"])[0]
                return reply({"issues":[{"key":key}] if self.placements.get(key)=="backlog" else []})
            raise AssertionError((method,p))
        assert r.url.host=="sheets.googleapis.com"
        assert r.headers["authorization"]=="Bearer fake-google"
        if self.sheet_denied:
            return reply({},403)
        if method=="GET":
            values=[self.headers[:]]
            for row in self.rows:
                clone=row[:]
                if q["valueRenderOption"] != "FORMULA":
                    clone[7]="Ready" if clone[0] else ""
                    clone[15]=1
                if q["valueRenderOption"] == "FORMATTED_VALUE" and clone[13] is not None:
                    clone[13]="28 Dec 2026"
                values.append(["" if v is None else v for v in clone])
            return reply({"values":values})
        assert p.endswith("/values:batchUpdate")
        data=json.loads(r.content)
        assert data["valueInputOption"]=="RAW"
        self.sheet_writes+=1
        for update in data["data"]:
            address=update["range"].split("!")[-1]
            col=re.match(r"([A-Z]+)(\d+)$",address)
            c=0
            for l in col.group(1):
                c=c*26+ord(l)-ord("A")+1
            n=int(col.group(2))-2
            # No formula writes.
            assert c-1 not in {7,15}
            self.rows[n][c-1]=update["values"][0][0]
        if self.sheet_uncertain:
            self.sheet_uncertain=False
            return reply({},503)
        return reply()


def setup(tmp_path):
    store=ConsoleStore(f"sqlite:///{tmp_path/'hq.db'}")
    iam=IAMConfig("https://iam.example.test","client","secret","https://console.example.test/auth/callback","secret",
                  frozenset({"founder@example.test","admin@example.test"}),frozenset())
    cfg=HQConfig(DEFAULT_ORG_ID,"founder@example.test","https://jira.example.test","DEMO","1","fake-user","fake-token",
                 "demo-sheet", google_token="fake-google", owners={"Developer":"account-1"})
    ext=External()
    app=create_app(store=store,iam_config=iam,hq_connector=HQConnector(cfg,httpx.Client(transport=httpx.MockTransport(ext.handle))))
    founder=TestClient(app)
    founder.cookies.set(COOKIE_NAME,sign_session({"sub":"founder","email":"founder@example.test","name":"Founder","role":"owner"},iam.session_secret))
    new=founder.post("/api/projects",json={"repo_id":"demo","display_name":"Demo"})
    assert new.status_code==200, new.text
    token=new.json()["ingest_token"]
    agent=TestClient(app)
    agent.headers.update({"Authorization":f"Bearer {token}"})
    admin=TestClient(app)
    admin.cookies.set(COOKIE_NAME,sign_session({"sub":"admin","email":"admin@example.test","name":"Admin","role":"owner"},iam.session_secret))
    return founder,agent,admin,ext,store


def payload(request_id="11111111-1111-4111-8111-111111111111",placement="current",sprint_id="10"):
    return {"repo_id":"demo","title":"Synthetic task","requirement":"Safe synthetic scope",
            "priority":"high","owner":"Developer","request_id":request_id,"placement":placement,"sprint_id":sprint_id,"internal_only":True}


def test_verified_registration_and_claim(tmp_path):
    founder,agent,admin,ext,store=setup(tmp_path)
    op=founder.get("/api/hq/intake-options")
    assert op.status_code==200 and len(op.json()["sprints"])==2
    assert admin.get("/api/hq/intake-options").status_code==403
    assert admin.post("/api/inbox",json=payload()).status_code==403
    unconfirmed=payload();unconfirmed["internal_only"]=False
    assert founder.post("/api/inbox",json=unconfirmed).status_code==400
    r=founder.post("/api/inbox",json=payload())
    assert r.status_code==200,r.text
    item=r.json()["item"]
    assert item["status"]=="queued",item
    assert item["hq_registration"]=={"jira_key":"DEMO-1","task_id":"T-01","placement":"current",
         "sprint_id":"10","registration_status":"registered","dispatch_allowed":True}
    assert "hq_meta_json" not in item
    assert founder.post("/api/inbox",json=payload()).json()["item"]["inbox_id"]==item["inbox_id"]
    assert ext.create_count==ext.sheet_writes==1
    assert agent.get("/api/v1/inbox").json()["items"][0]["hq_registration"]["dispatch_allowed"] is True
    c=agent.post(f"/api/v1/inbox/{item['inbox_id']}/claim")
    assert c.status_code==200 and c.json()["item"]["hq_registration"]["dispatch_allowed"] is True
    assert agent.post(f"/api/v1/inbox/{item['inbox_id']}/claim").status_code==409
    other_token,_=store.create_token("demo","other@example.test",org_id=DEFAULT_ORG_ID)
    other=TestClient(founder.app,headers={"Authorization":f"Bearer {other_token}"})
    assert other.get("/api/v1/inbox?status=in_progress").json()["items"]==[]
    assert other.post(f"/api/v1/inbox/{item['inbox_id']}/status",json={"status":"done"}).status_code==403
    assert ext.rows[0][15]=="=1"
    ext.active="closed"
    assert agent.get("/api/v1/inbox?status=in_progress").json()["items"][0]["hq_registration"]["dispatch_allowed"] is False
    assert founder.get("/api/hq").json()["schedules"]["source_status"]=="unavailable"
    assert all(x["activity"]=="unknown" for x in founder.get("/api/hq").json()["specialists"])
    store.close()


def test_backlog_future_and_stale_claim_are_parked(tmp_path):
    founder,agent,admin,ext,store=setup(tmp_path)
    for n,place,sprint in [(1,"backlog",""),(2,"future","20")]:
        req=payload(str(n)*32,place,sprint)
        r=founder.post("/api/inbox",json=req)
        assert r.status_code==200,r.text
        item=r.json()["item"]
        assert item["hq_registration"]["registration_status"]=="registered",item
        assert item["status"]=="needs_info" and not item["hq_registration"]["dispatch_allowed"]
        assert agent.post(f"/api/v1/inbox/{item['inbox_id']}/claim").status_code==409
        assert founder.post(f"/api/inbox/{item['inbox_id']}/requeue",json={}).json()["item"]["status"]=="needs_info"
    item=founder.post("/api/inbox",json=payload("3"*32)).json()["item"]
    ext.active="closed"
    assert agent.get("/api/v1/inbox").json()["items"]==[]
    assert agent.post(f"/api/v1/inbox/{item['inbox_id']}/claim").status_code==409
    assert agent.post(f"/api/v1/inbox/{item['inbox_id']}/status",json={"status":"queued"}).status_code==403
    store.close()


def test_retry_recovers_uncertain_remote_commits_without_duplicate(tmp_path):
    founder,agent,admin,ext,store=setup(tmp_path)
    ext.create_uncertain=True
    a=founder.post("/api/inbox",json=payload()).json()["item"]
    assert a["hq_registration"]["registration_status"]=="failed" and not a["hq_registration"]["dispatch_allowed"]
    assert agent.get("/api/v1/inbox").json()["items"]==[]
    ext.sheet_uncertain=True
    b=founder.post("/api/inbox",json=payload()).json()["item"]
    assert b["inbox_id"]==a["inbox_id"] and b["hq_registration"]["registration_status"]=="failed"
    c=founder.post("/api/inbox",json=payload()).json()["item"]
    assert c["status"]=="queued", c
    assert ext.create_count==ext.sheet_writes==1
    different=payload();different["title"]="different"
    assert founder.post("/api/inbox",json=different).status_code==409
    store.close()


def test_permission_denial_and_legacy_queue_fail_closed(tmp_path):
    founder,agent,admin,ext,store=setup(tmp_path)
    ext.sheet_denied=True
    a=founder.post("/api/inbox",json=payload()).json()["item"]
    assert a["status"]=="needs_info" and a["hq_registration"]["registration_status"]=="failed"
    assert agent.post(f"/api/v1/inbox/{a['inbox_id']}/claim").status_code==409
    ext.sheet_denied=False
    assert founder.post("/api/inbox",json=payload()).json()["item"]["status"]=="queued"
    legacy=store.create_inbox_item(org_id=DEFAULT_ORG_ID,repo_id="demo",title="Legacy",requirement="Do not execute",created_by="founder")
    listed=agent.get("/api/v1/inbox").json()["items"]
    assert all(i["inbox_id"]!=legacy["inbox_id"] for i in listed)
    assert agent.post(f"/api/v1/inbox/{legacy['inbox_id']}/claim").status_code==409
    assert admin.post("/api/approvals",json={"repo_id":"demo","task_id":"T-01","action":"approve"}).status_code==403
    assert founder.post("/api/approvals",json={"repo_id":"demo","task_id":"T-01","action":"approve","merge":True}).status_code==403
    store.close()

def test_agent_progress_returns_minimal_feedback_without_auto_close(tmp_path, monkeypatch):
    founder,agent,admin,ext,store=setup(tmp_path)
    monkeypatch.setattr("agentkit_console.app.send_via_sendrin", lambda *args, **kwargs: True)
    item=founder.post("/api/inbox",json=payload()).json()["item"]
    assert agent.post(f"/api/v1/inbox/{item['inbox_id']}/claim").status_code==200
    r=agent.post(f"/api/v1/inbox/{item['inbox_id']}/status",json={"status":"done","note":"Sensitive fixture detail"})
    assert r.status_code==200,r.text
    assert r.json()["item"]["hq_feedback_status"]=="synced"
    prop=ext.properties["DEMO-1"]
    assert prop["execution_status"]=="done" and prop["human_acceptance_required"] is True
    assert "Sensitive fixture detail" not in str(prop)
    assert "[AgentKit Console status] done" in ext.rows[0][14]
    assert "Sensitive fixture detail" not in ext.rows[0][14]
    assert ext.rows[0][6]=="Not started"  # Not auto-closed or falsely accepted.
    assert ext.rows[0][15]=="=1"
    store.close()
