"""Opt-in, tenant-scoped HQ registration using Jira and Google Sheets.

No credential, URL or customer data is logged.  The caller persists each
registration checkpoint before another external write can occur.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import json
import os
import re
from typing import Any, Callable
from urllib.parse import quote, urlparse

import httpx


class HQError(Exception):
    """Sanitized, actionable registration or availability failure."""


def _safe_https(url: str) -> str:
    p = urlparse(url)
    if p.scheme != "https" or not p.netloc or p.username or p.password or p.query or p.fragment:
        raise ValueError("HQ endpoints must be HTTPS URLs without credentials, query or fragment")
    return url.rstrip("/")


@dataclass(frozen=True)
class HQConfig:
    org_id: str
    founder_email: str
    jira_url: str
    jira_project: str
    jira_board: str
    jira_user: str
    jira_token: str = field(repr=False)
    sheet_id: str = ""
    sheet_tab: str = "Tasks"
    sheet_max_row: int = 500
    sheet_last_column: str = "AK"
    google_token: str = field(default="", repr=False)
    owners: dict[str, str] = field(default_factory=dict)
    schedule_url: str = ""
    schedule_token: str = field(default="", repr=False)
    telemetry_repo: str = ""
    registration_mode: str = "direct"

    def __post_init__(self) -> None:
        if self.registration_mode not in {"direct", "agent"}:
            raise ValueError("Unknown HQ registration mode")
        if self.registration_mode == "direct":
            _safe_https(self.jira_url)
        if self.schedule_url:
            _safe_https(self.schedule_url)
            if not self.schedule_token:
                raise ValueError("HQ schedule endpoint requires a scoped token")
        if not (self.org_id and self.founder_email and self.owners):
            raise ValueError("HQ configuration incomplete")
        if self.registration_mode == "direct" and not (self.jira_user and self.jira_token and self.sheet_id):
            raise ValueError("HQ configuration incomplete; no enabled workspace may start partially configured")
        if self.registration_mode == "direct" and (not re.fullmatch(r"[A-Z][A-Z0-9_]*", self.jira_project) or not self.jira_board.isdecimal()):
            raise ValueError("HQ Jira project or board invalid")
        if not (self.sheet_tab and 2 <= self.sheet_max_row <= 10000 and re.fullmatch(r"[A-Z]{1,2}", self.sheet_last_column)):
            raise ValueError("HQ sheet range invalid")
        if any(not isinstance(k, str) or not k or not isinstance(v, str) or not v for k, v in self.owners.items()):
            raise ValueError("HQ owners must map display names to Jira account IDs")

    @classmethod
    def from_env(cls) -> "HQConfig | None":
        get = os.environ.get
        org = get("HQ_WORKSPACE_ID", "").strip()
        mode = get("HQ_REGISTRATION_MODE", "direct").strip()
        if not org:
            if mode == "agent":
                raise RuntimeError("Agent HQ mode needs a workspace")
            return None
        try:
            owners = json.loads(get("HQ_AGENT_OWNERS_JSON" if mode == "agent" else "HQ_ASSIGNEES_JSON", "{}"))
            if not isinstance(owners, dict):
                raise ValueError("HQ_ASSIGNEES_JSON must be an object")
            return cls(
                org_id=org, founder_email=get("HQ_FOUNDER_EMAIL", "").strip().lower(),
                jira_url=get("HQ_JIRA_URL", ""), jira_project=get("HQ_JIRA_PROJECT", ""),
                jira_board=get("HQ_JIRA_BOARD_ID", ""), jira_user=get("HQ_JIRA_USER", ""),
                jira_token=get("HQ_JIRA_API_TOKEN", ""), sheet_id=get("HQ_SHEET_ID", ""),
                sheet_tab=get("HQ_SHEET_TAB", "Tasks"), sheet_max_row=int(get("HQ_SHEET_MAX_ROW", "500")),
                sheet_last_column=get("HQ_SHEET_LAST_COLUMN", "AK"),
                google_token=get("HQ_GOOGLE_ACCESS_TOKEN", ""), owners=owners,
                schedule_url=get("HQ_SCHEDULES_URL", ""), schedule_token=get("HQ_SCHEDULES_TOKEN", ""),
                telemetry_repo=get("HQ_TELEMETRY_REPO", ""), registration_mode=mode,
            )
        except (ValueError, TypeError, json.JSONDecodeError):
            raise RuntimeError("Invalid HQ connector configuration; refusing to enable workspace") from None


def public_registration(data: dict[str, Any]) -> dict[str, Any]:
    """Only these fields reach agents; no owner account IDs or retry internals."""
    result = {k: data.get(k, v) for k, v in {
        "jira_key": "", "task_id": "", "placement": "", "sprint_id": "",
        "registration_status": "pending", "dispatch_allowed": False,
    }.items()}
    if data.get("registration_mode") == "agent":
        result.update({k: data.get(k, v) for k, v in {
            "registration_mode":"agent", "request_id":"", "owner":"", "assigned_developer":"",
            "evidence_source":"receiving_agent", "reported_ready":False, "reported_verified":False,
            "reported_at":"", "requested_sprint_id":"",
        }.items()})
    return result


def _column(n: int) -> str:
    s = ""
    while n >= 0:
        n, r = divmod(n, 26)
        s = chr(65 + r) + s
        n -= 1
    return s


def _cell(row: list[Any], i: int) -> str:
    return str(row[i]).strip() if i < len(row) else ""


def _monday(value: str) -> str:
    try:
        d = date.fromisoformat(value[:10])
    except ValueError:
        raise HQError("Sprint has no valid start date") from None
    # The workbook's sprint selector is a Monday date. Use the sprint start's calendar date.
    return (d - timedelta(days=d.weekday())).isoformat()


class HQConnector:
    def __init__(self, cfg: HQConfig, client: httpx.Client | None = None):
        self.config = cfg
        self.http = client or httpx.Client(timeout=10, follow_redirects=False)

    def _json(self, method: str, url: str, *, service: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = self.http.request(method, url, **kwargs)
            response.raise_for_status()
            if not response.content:
                return {}
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except httpx.HTTPStatusError as e:
            raise HQError(f"{service} request failed (HTTP {e.response.status_code}); verify connector access") from None
        except (httpx.HTTPError, ValueError, TypeError):
            raise HQError(f"{service} response unavailable; registration remains blocked") from None

    def _jira(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        return self._json(method, self.config.jira_url.rstrip("/") + path, service="Jira",
                          auth=(self.config.jira_user, self.config.jira_token), **kwargs)

    def _google_auth(self) -> str:
        if self.config.google_token:
            return self.config.google_token
        # Optional dependency; application default credentials may supply narrowly scoped
        # access without persisting a bearer token in the Console database.
        try:
            import google.auth
            from google.auth.transport.requests import Request
            credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/spreadsheets"])
            credentials.refresh(Request())
            if not credentials.token:
                raise ValueError()
            return str(credentials.token)
        except Exception:
            raise HQError("Google Sheets credentials unavailable; use authorized service account or token") from None

    def _sheet(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        root = "https://sheets.googleapis.com/v4/spreadsheets/" + quote(self.config.sheet_id, safe="")
        return self._json(method, root + path, service="Google Sheets",
                          headers={"Authorization": "Bearer " + self._google_auth()}, **kwargs)

    def sprints(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        start = 0
        for _ in range(20):
            page = self._jira("GET", f"/rest/agile/1.0/board/{self.config.jira_board}/sprint",
                              params={"state": "active,future", "startAt": start, "maxResults": 50})
            values = page.get("values", [])
            if not isinstance(values, list):
                raise HQError("Jira sprint response invalid")
            for s in values:
                if not isinstance(s, dict):
                    continue
                sid = str(s.get("id", ""))
                if sid.isdecimal() and s.get("state") in {"active", "future"}:
                    rows.append({"id": sid, "name": str(s.get("name", ""))[:200],
                                 "state": s["state"], "start_date": s.get("startDate"), "end_date": s.get("endDate")})
            if page.get("isLast", True):
                return rows
            if not values:
                raise HQError("Jira sprint paging incomplete")
            start += len(values)
        raise HQError("Jira sprint result exceeds safe paging limit")

    def _sprint(self, placement: str, sprint_id: str) -> dict[str, Any] | None:
        if placement == "backlog" and not sprint_id:
            return None
        if placement not in {"current", "future"} or not sprint_id.isdecimal():
            raise HQError("Choose backlog or an eligible Jira sprint")
        match = next((s for s in self.sprints() if s["id"] == sprint_id), None)
        target_state = "active" if placement == "current" else "future"
        if not match or match["state"] != target_state:
            raise HQError("Selected Jira sprint is no longer eligible")
        return match

    def _external_marker(self, inbox_id: str) -> str:
        if not re.fullmatch(r"req_[a-f0-9]{10,64}", inbox_id):
            raise HQError("Inbox identifier invalid")
        return "agentkit-hq-" + inbox_id

    def _find_issue(self, marker: str) -> str:
        result = self._jira("GET", "/rest/api/3/search/jql", params={
            "jql": f'project = "{self.config.jira_project}" AND labels = "{marker}"',
            "fields": "key", "maxResults": 2,
        })
        issues = result.get("issues")
        if not isinstance(issues, list):
            raise HQError("Jira idempotency search incomplete")
        if len(issues) > 1 or result.get("nextPageToken"):
            raise HQError("Duplicate Jira registrations found; owner must reconcile")
        return str(issues[0].get("key", "")) if issues else ""

    def _issue(self, key: str, marker: str, owner: str) -> dict[str, Any]:
        if not re.fullmatch(re.escape(self.config.jira_project) + r"-[0-9]+", key):
            raise HQError("Jira issue outside configured project")
        issue = self._jira("GET", "/rest/api/3/issue/" + quote(key, safe=""),
                           params={"fields": "labels,assignee,status,project"})
        fields = issue.get("fields") or {}
        if (issue.get("key") != key or marker not in (fields.get("labels") or [])
                or (fields.get("project") or {}).get("key") != self.config.jira_project
                or (fields.get("assignee") or {}).get("accountId") != self.config.owners.get(owner)):
            raise HQError("Jira registration, project or owner mismatch")
        return issue

    def _in_sprint(self, key: str, sprint_id: str) -> bool:
        result = self._jira("GET", f"/rest/agile/1.0/sprint/{sprint_id}/issue",
                            params={"jql": f'key = "{key}"', "fields": "key", "maxResults": 2})
        return any(i.get("key") == key for i in result.get("issues", []) if isinstance(i, dict))

    def _in_backlog(self, key: str) -> bool:
        result = self._jira("GET", f"/rest/agile/1.0/board/{self.config.jira_board}/backlog",
                            params={"jql": f'key = "{key}"', "fields": "key", "maxResults": 2})
        return any(i.get("key") == key for i in result.get("issues", []) if isinstance(i, dict))

    def _sheet_range(self, suffix: str) -> str:
        tab = "'" + self.config.sheet_tab.replace("'", "''") + "'"
        return tab + "!" + suffix

    def _rows(self, render: str = "FORMATTED_VALUE") -> tuple[dict[str, int], list[list[Any]]]:
        rng = quote(self._sheet_range(f"A1:{self.config.sheet_last_column}{self.config.sheet_max_row}"), safe="")
        data = self._sheet("GET", "/values/" + rng, params={"valueRenderOption": render})
        all_rows = data.get("values", [])
        if not isinstance(all_rows, list) or not all_rows:
            raise HQError("Tasks sheet header missing")
        h = {str(v).strip(): i for i, v in enumerate(all_rows[0]) if str(v).strip()}
        required = {"Task ID", "Task", "Department", "Product or client", "Owner", "Priority", "Status",
                    "Can it start?", "Assigned", "Finished when", "Tracked in", "Issue or PR link",
                    "Founder approval", "Sprint (Monday)", "Notes"}
        if not required.issubset(h) or len(h) != len([v for v in all_rows[0] if str(v).strip()]):
            raise HQError("Tasks sheet header mismatch or duplicate columns")
        return h, all_rows[1:]

    def _sheet_existing(self, key: str) -> tuple[dict[str, int], list[Any] | None]:
        h, rows = self._rows()
        url = f"{self.config.jira_url.rstrip('/')}/browse/{key}"
        found = [row for row in rows if _cell(row, h["Issue or PR link"]) in {url, key}]
        if len(found) > 1:
            raise HQError("Duplicate matching Tasks rows; owner must reconcile")
        return h, found[0] if found else None

    def _register_sheet(self, item: dict[str, Any], meta: dict[str, Any], sprint: dict[str, Any] | None,
                        checkpoint: Callable[[dict[str, Any]], None]) -> str:
        key = meta["jira_key"]
        h, existing = self._sheet_existing(key)
        if existing:
            task_id = _cell(existing, h["Task ID"])
            if not task_id or _cell(existing, h["Owner"]) != meta["owner"]:
                raise HQError("Existing Tasks row has missing task ID or owner mismatch")
            h, all_rows = self._rows()
            if sum(_cell(row, h["Task ID"]) == task_id for row in all_rows) != 1:
                raise HQError("Tasks ID conflict; owner must reconcile")
            return task_id

        # Reserve an existing, formula-provisioned blank row without appending rows or
        # changing format/formulas. Never blindly repeat an uncertain write.
        if meta.get("sheet_write_attempted"):
            raise HQError("Prior Tasks write is unresolved; verify the exact matching row before retry")
        headers, rows = self._rows("FORMULA")
        occupied = [row for row in rows if _cell(row, headers["Task ID"])]
        nums = [int(m.group(1)) for row in occupied
                if (m := re.fullmatch(r"T-(\d+)", _cell(row, headers["Task ID"])))]
        task_id = f"T-{max(nums, default=0)+1:02d}"
        inputs = ["Task ID", "Task", "Department", "Product or client", "Owner", "Priority", "Status",
                  "Assigned", "Finished when", "Tracked in", "Issue or PR link", "Founder approval",
                  "Sprint (Monday)", "Notes"]
        free = next((i for i, row in enumerate(rows, start=2)
                     if all(not _cell(row, headers[name]) for name in inputs)
                     and _cell(row, headers["Can it start?"]).startswith("=")), None)
        if free is None:
            raise HQError("No empty formula-provisioned Tasks row in configured range")
        values = {"Task ID": task_id, "Task": item["title"], "Department": "Product & Engineering",
                  "Product or client": item["repo_id"], "Owner": meta["owner"], "Priority":
                  {"urgent":"P0", "high":"P1", "normal":"P2", "low":"P3"}.get(item["priority"], "P2"),
                  "Status":"Not started", "Assigned": (date.today() - date(1899, 12, 30)).days,
                  "Finished when": item["requirement"], "Tracked in":"Jira",
                  "Issue or PR link": f"{self.config.jira_url.rstrip('/')}/browse/{key}",
                  "Founder approval":"None", "Notes": "Registered from Console; internal work only; separate approval for restricted action."}
        if sprint:
            values["Sprint (Monday)"] = (date.fromisoformat(_monday(sprint.get("start_date") or "")) - date(1899, 12, 30)).days
        meta.update(sheet_write_attempted=True, reserved_task_id=task_id)
        checkpoint(meta)
        # Re-read immediately before the write to reduce the race with human edits.
        # Sheets does not offer a conditional compare-and-swap: operational rollout
        # still requires a single registration writer for this range.
        h2, r2 = self._rows("FORMULA")
        if (h2 != headers or free - 2 >= len(r2)
                or any(_cell(r2[free - 2], headers[name]) for name in inputs)
                or any(_cell(r, headers["Task ID"]) == task_id for r in r2)):
            raise HQError("Tasks row changed before registration; owner must reconcile")
        data = [{"range": self._sheet_range(f"{_column(headers[name])}{free}"), "values": [[val]]} for name, val in values.items()]
        self._sheet("POST", "/values:batchUpdate", json={"valueInputOption": "RAW", "data": data})
        h, existing = self._sheet_existing(key)
        if existing is None or _cell(existing, h["Task ID"]) != task_id or _cell(existing, h["Owner"]) != meta["owner"]:
            raise HQError("Tasks row write could not be verified")
        # Detect duplicate IDs as a result of any competing writer.
        h, all_rows = self._rows()
        if sum(_cell(row, h["Task ID"]) == task_id for row in all_rows) != 1:
            raise HQError("Tasks ID conflict; owner must reconcile before dispatch")
        return task_id

    def register(self, item: dict[str, Any], meta: dict[str, Any], checkpoint: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        meta = dict(meta)
        meta.update(registration_status="pending", dispatch_allowed=False)
        owner = str(meta.get("owner", ""))
        if owner not in self.config.owners:
            raise HQError("Choose an authorized HQ task owner")
        placement, sprint_id = str(meta.get("placement", "")), str(meta.get("sprint_id", ""))
        sprint = self._sprint(placement, sprint_id)
        marker = self._external_marker(item["inbox_id"])
        key = meta.get("jira_key") or self._find_issue(marker)
        if not key:
            if meta.get("jira_create_attempted"):
                raise HQError("Prior Jira submission unresolved; verify stable external request label before retry")
            meta["jira_create_attempted"] = True
            checkpoint(meta)
            result = self._jira("POST", "/rest/api/3/issue", json={"fields":{
                "project":{"key":self.config.jira_project}, "issuetype":{"name":"Task"},
                "summary":item["title"][:255], "description":{"type":"doc","version":1,
                "content":[{"type":"paragraph","content":[{"type":"text","text":line}]} if line else {"type":"paragraph","content":[]}
                           for line in item["requirement"].splitlines()]},
                "assignee":{"accountId":self.config.owners[owner]}, "labels":[marker]}})
            key = str(result.get("key", ""))
            if not key:
                raise HQError("Jira create did not return a verifiable issue key")
        self._issue(key, marker, owner)
        meta.update(jira_key=key)
        checkpoint(meta)
        if sprint:
            if not self._in_sprint(key, sprint_id):
                self._jira("POST", f"/rest/agile/1.0/sprint/{sprint_id}/issue", json={"issues":[key]})
            if not self._in_sprint(key, sprint_id):
                raise HQError("Jira issue sprint assignment not verified")
        elif not self._in_backlog(key):
            self._jira("POST", "/rest/agile/1.0/backlog/issue", json={"issues":[key]})
            if not self._in_backlog(key):
                raise HQError("Jira issue backlog placement not verified")
        task_id = self._register_sheet(item, meta, sprint, checkpoint)
        meta.update(task_id=task_id, registration_status="registered", dispatch_allowed=False)
        meta["dispatch_allowed"] = self.eligible(item, meta)
        checkpoint(meta)
        return meta

    def eligible(self, item: dict[str, Any], meta: dict[str, Any]) -> bool:
        if (meta.get("registration_status") != "registered" or meta.get("placement") != "current"
                or not meta.get("jira_key") or not meta.get("task_id") or not meta.get("sprint_id")):
            return False
        try:
            sprint = self._sprint("current", str(meta["sprint_id"]))
            issue = self._issue(meta["jira_key"], self._external_marker(item["inbox_id"]), meta.get("owner", ""))
            if ((issue["fields"].get("status") or {}).get("statusCategory") or {}).get("key") not in {"new", "indeterminate"}:
                return False
            if not self._in_sprint(meta["jira_key"], str(meta["sprint_id"])):
                return False
            h, row = self._sheet_existing(meta["jira_key"])
            if row is None:
                return False
            monday = _monday(sprint.get("start_date") or "")
            # Date comparison uses unformatted serial values to avoid locale assumptions.
            uh, raw_rows = self._rows("UNFORMATTED_VALUE")
            raw = [r for r in raw_rows if _cell(r, uh["Task ID"]) == meta["task_id"]]
            day_serial = str((date.fromisoformat(monday) - date(1899, 12, 30)).days)
            return (
                len(raw) == 1 and _cell(raw[0], uh["Sprint (Monday)"]) == day_serial
                and _cell(row, h["Task ID"]) == meta["task_id"]
                and _cell(row, h["Owner"]) == meta.get("owner")
                and _cell(row, h["Status"]).lower() in {"not started","in progress"}
                and _cell(row, h["Can it start?"]).lower() in {"ready", "under way"}
                and _cell(row, h["Founder approval"]).lower() == "none"
            )
        except (HQError, KeyError, TypeError, AttributeError):
            return False

    def report_progress(self, item: dict[str, Any], meta: dict[str, Any]) -> None:
        """Return minimal execution evidence to HQ; never auto-close Jira/Tasks."""
        if meta.get("registration_status") != "registered":
            raise HQError("Progress feedback needs verified HQ registration")
        key, task = str(meta.get("jira_key", "")), str(meta.get("task_id", ""))
        self._issue(key, self._external_marker(item["inbox_id"]), str(meta.get("owner", "")))
        h, rows = self._rows()
        url = f"{self.config.jira_url.rstrip('/')}/browse/{key}"
        matching = [(n, row) for n, row in enumerate(rows, start=2)
                    if _cell(row, h["Issue or PR link"]) in {url, key}]
        if (len(matching) != 1 or _cell(matching[0][1], h["Task ID"]) != task
                or sum(_cell(row, h["Task ID"]) == task for row in rows) != 1
                or _cell(matching[0][1], h["Owner"]) != meta.get("owner")):
            raise HQError("Progress feedback matching Tasks row not verified")
        row_number, row = matching[0]
        state = item["status"]
        if state not in {"in_progress", "needs_info", "rejected", "done"}:
            raise HQError("Unsupported HQ feedback state")
        stamp = str(item["updated_at"])
        # PUT property and replacement note are idempotent for the same status.
        # Never copy requirement text, private execution notes, or logs.
        self._jira("PUT", "/rest/api/3/issue/" + quote(key, safe="") + "/properties/agentkit-console",
                   json={"request_id": item["inbox_id"], "task_id": task, "execution_status": state,
                         "observed_at": stamp, "human_acceptance_required": True})
        prefix = "[AgentKit Console status] "
        current = _cell(row, h["Notes"])
        preserved = "\n".join(line for line in current.splitlines() if not line.startswith(prefix))
        note = prefix + state + " at " + stamp + " — execution evidence only; human acceptance required."
        desired = (preserved + "\n" if preserved else "") + note
        if desired != current:
            self._sheet("POST", "/values:batchUpdate", json={"valueInputOption":"RAW", "data":[
                {"range": self._sheet_range(f"{_column(h['Notes'])}{row_number}"), "values":[[desired]]}
            ]})
        h2, verified = self._sheet_existing(key)
        if verified is None or _cell(verified, h2["Notes"]) != desired:
            raise HQError("Tasks progress feedback not verified")

    def schedules(self) -> dict[str, Any]:
        if not self.config.schedule_url:
            return {"source_status":"unavailable", "source":"No authorized scheduler connector configured", "items":[]}
        try:
            result = self._json("GET", self.config.schedule_url, service="Scheduler",
                                headers={"Authorization":"Bearer " + self.config.schedule_token})
            items = result.get("items")
            if not isinstance(items, list):
                raise HQError("schedule source invalid")
            # Explicit allowlist: do not expose task commands, tokens, inputs or logs.
            known = {"id", "name", "source", "state", "next_run", "last_run", "last_result"}
            safe = [{k: str(v)[:300] if v is not None else None for k,v in item.items() if k in known}
                    for item in items[:1000] if isinstance(item, dict)]
            return {"source_status":"observed", "source":"Authorized scheduler metadata", "items":safe}
        except HQError:
            return {"source_status":"unavailable", "source":"Scheduler connector unreachable", "items":[]}
