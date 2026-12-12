"""GitHub App authentication, signed webhook verification, and repo sync for AgentKit Console."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from agentkit_console.store import ConsoleStore

TASK_QUEUES = ("backlog", "in-progress", "review", "waiting-review", "waiting-owner", "done")
TASK_ID_RE = re.compile(r"\b(TASK-\d+)\b")


@dataclass(frozen=True)
class GitHubAppConfig:
    app_id: str
    app_slug: str
    private_key: str
    webhook_secret: str

    @property
    def enabled(self) -> bool:
        return bool(self.app_id and self.private_key)

    @classmethod
    def from_env(cls) -> GitHubAppConfig:
        raw_key = os.environ.get("GITHUB_APP_PRIVATE_KEY", "").replace("\\n", "\n").strip()
        return cls(
            app_id=os.environ.get("GITHUB_APP_ID", "").strip(),
            app_slug=os.environ.get("GITHUB_APP_SLUG", "").strip(),
            private_key=raw_key,
            webhook_secret=os.environ.get("GITHUB_WEBHOOK_SECRET", "").strip(),
        )


def verify_github_signature(body: bytes, signature_header: str | None, secret: str) -> bool:
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature_header, expected)


def build_app_jwt(cfg: GitHubAppConfig) -> str:
    now = int(time.time())
    payload = {"iat": now - 60, "exp": now + 540, "iss": cfg.app_id}
    return jwt.encode(payload, cfg.private_key, algorithm="RS256")


def get_installation_token(cfg: GitHubAppConfig, installation_id: str, *, client: httpx.Client | None = None) -> str:
    app_jwt = build_app_jwt(cfg)
    headers = {"Authorization": f"Bearer {app_jwt}", "Accept": "application/vnd.github+json"}
    url = f"https://api.github.com/app/installations/{installation_id}/access_tokens"
    if client is not None:
        resp = client.post(url, headers=headers)
        resp.raise_for_status()
        return str(resp.json()["token"])
    with httpx.Client(timeout=10.0) as c:
        resp = c.post(url, headers=headers)
        resp.raise_for_status()
        return str(resp.json()["token"])


def list_installation_repos(token: str, *, client: httpx.Client | None = None) -> list[dict[str, Any]]:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    url = "https://api.github.com/installation/repositories?per_page=100"
    if client is not None:
        resp = client.get(url, headers=headers)
        resp.raise_for_status()
        return list(resp.json().get("repositories") or [])
    with httpx.Client(timeout=10.0) as c:
        resp = c.get(url, headers=headers)
        resp.raise_for_status()
        return list(resp.json().get("repositories") or [])


def parse_task_markdown(task_id: str, queue: str, text: str) -> dict[str, Any]:
    title = task_id
    risk = "Medium"
    owner_agent = "builder"
    claimed_by = "unclaimed"
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("# "):
            title = s[2:].strip()
        elif s.lower().startswith("- risk:"):
            risk = s.split(":", 1)[1].strip() or "Medium"
        elif s.lower().startswith("- owner agent:"):
            owner_agent = s.split(":", 1)[1].strip() or "builder"
        elif s.lower().startswith("- claimed by:"):
            claimed_by = s.split(":", 1)[1].strip() or "unclaimed"
    return {
        "task_id": task_id,
        "title": title,
        "risk": risk,
        "status": queue,
        "owner_agent": owner_agent,
        "claimed_by": claimed_by,
    }


def _decode_github_file(data: dict[str, Any]) -> str:
    content = str(data.get("content") or "")
    if data.get("encoding") == "base64":
        return base64.b64decode(content).decode("utf-8", errors="replace")
    return content


def sync_github_repo(
    store: ConsoleStore,
    *,
    org_id: str,
    full_name: str,
    github_token: str,
    repo_id: str = "",
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Fetch ecosystem.yaml, tasks/*/*.md, PRs, and CI status from GitHub into Postgres."""
    owns_client = client is None
    c = client or httpx.Client(timeout=12.0)
    headers = {"Authorization": f"Bearer {github_token}", "Accept": "application/vnd.github+json"}
    rid = repo_id or full_name.rsplit("/", 1)[-1]
    try:
        # 1. Read ecosystem.yaml if present
        display_name = rid
        product_name = rid
        profile = "standard"
        branch = ""
        eco_resp = c.get(f"https://api.github.com/repos/{full_name}/contents/ecosystem.yaml", headers=headers)
        if eco_resp.status_code == 200:
            eco_text = _decode_github_file(eco_resp.json())
            for ln in eco_text.splitlines():
                s = ln.strip()
                if s.startswith("display_name:"):
                    display_name = s.split(":", 1)[1].split("#", 1)[0].strip().strip("\"'") or display_name
                elif s.startswith("product:"):
                    product_name = s.split(":", 1)[1].split("#", 1)[0].strip().strip("\"'") or product_name
                elif s.startswith("profile:"):
                    profile = s.split(":", 1)[1].split("#", 1)[0].strip().strip("\"'") or profile
                elif s.startswith("integration_branch:"):
                    branch = s.split(":", 1)[1].split("#", 1)[0].strip().strip("\"'") or branch

        store.upsert_project(
            rid,
            display_name,
            product_name=product_name,
            profile=profile,
            org_id=org_id,
            onboarding_mode="github",
            github_repo_full_name=full_name,
        )

        # 2. Fetch PRs and match to TASK-XXX
        pr_by_task: dict[str, dict[str, Any]] = {}
        pr_resp = c.get(f"https://api.github.com/repos/{full_name}/pulls?state=all&per_page=30", headers=headers)
        if pr_resp.status_code == 200:
            for pr in pr_resp.json():
                hay = f"{pr.get('title', '')} {(pr.get('head') or {}).get('ref', '')}"
                for tid in TASK_ID_RE.findall(hay):
                    if tid not in pr_by_task:
                        sha = str((pr.get("head") or {}).get("sha") or "")
                        ci_status = ""
                        if sha and pr.get("state") == "open":
                            cr_resp = c.get(
                                f"https://api.github.com/repos/{full_name}/commits/{sha}/check-runs",
                                headers=headers,
                            )
                            if cr_resp.status_code == 200:
                                runs = cr_resp.json().get("check_runs") or []
                                if runs:
                                    conclusions = {r.get("conclusion") or r.get("status") for r in runs}
                                    if any(x in conclusions for x in ("failure", "timed_out", "cancelled")):
                                        ci_status = "failing"
                                    elif all(x == "success" for x in conclusions):
                                        ci_status = "passing"
                                    else:
                                        ci_status = "pending"
                        pr_by_task[tid] = {
                            "pr_number": pr.get("number"),
                            "pr_url": pr.get("html_url") or "",
                            "pr_state": "merged" if pr.get("merged_at") else str(pr.get("state") or ""),
                            "ci_status": ci_status,
                            "head_sha": sha,
                        }

        # 3. Fetch tasks/{queue}/TASK-*.md
        ref_qs = f"?ref={branch}" if branch else ""
        synced: list[dict[str, Any]] = []
        for queue in TASK_QUEUES:
            q_resp = c.get(f"https://api.github.com/repos/{full_name}/contents/tasks/{queue}{ref_qs}", headers=headers)
            if q_resp.status_code != 200 and ref_qs:
                q_resp = c.get(f"https://api.github.com/repos/{full_name}/contents/tasks/{queue}", headers=headers)
                ref_qs_file = ""
            else:
                ref_qs_file = ref_qs
            if q_resp.status_code != 200 or not isinstance(q_resp.json(), list):
                continue
            for item in q_resp.json():
                name = str(item.get("name") or "")
                if not (name.startswith("TASK-") and name.endswith(".md")):
                    continue
                tid = name[:-3]
                f_resp = c.get(f"https://api.github.com/repos/{full_name}/contents/tasks/{queue}/{name}{ref_qs_file}", headers=headers)
                if f_resp.status_code != 200:
                    continue
                parsed = parse_task_markdown(tid, queue, _decode_github_file(f_resp.json()))
                if tid in pr_by_task:
                    parsed.update(pr_by_task[tid])
                    if parsed["pr_state"] == "merged" and parsed["status"] != "done":
                        parsed["status"] = "done"
                synced.append(parsed)

        count = store.replace_synced_tasks(org_id, rid, synced)
        return {"repo_id": rid, "full_name": full_name, "synced_tasks": count}
    finally:
        if owns_client:
            c.close()


def submit_pr_decision(
    *,
    github_token: str,
    full_name: str,
    pr_number: int,
    action: str,
    commit_sha: str = "",
    reason: str = "",
    merge: bool = False,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Post a real GitHub PR review (and optional merge) via the GitHub App installation token."""
    if action not in {"approve", "request_changes"}:
        raise ValueError("action must be 'approve' or 'request_changes'")
    event = "APPROVE" if action == "approve" else "REQUEST_CHANGES"
    headers = {"Authorization": f"Bearer {github_token}", "Accept": "application/vnd.github+json"}
    owns_client = client is None
    c = client or httpx.Client(timeout=12.0)
    try:
        review_body: dict[str, Any] = {
            "event": event,
            "body": reason or ("Approved via AgentKit Console" if action == "approve" else "Changes requested via AgentKit Console"),
        }
        if commit_sha:
            review_body["commit_id"] = commit_sha
        r_rev = c.post(
            f"https://api.github.com/repos/{full_name}/pulls/{pr_number}/reviews",
            headers=headers,
            json=review_body,
        )
        r_rev.raise_for_status()
        status = f"reviewed:{event.lower()}"
        if action == "approve" and merge:
            merge_body: dict[str, Any] = {"merge_method": "squash"}
            if commit_sha:
                merge_body["sha"] = commit_sha
            r_mrg = c.put(
                f"https://api.github.com/repos/{full_name}/pulls/{pr_number}/merge",
                headers=headers,
                json=merge_body,
            )
            r_mrg.raise_for_status()
            status = "merged"
        return {"github_status": status}
    finally:
        if owns_client:
            c.close()
