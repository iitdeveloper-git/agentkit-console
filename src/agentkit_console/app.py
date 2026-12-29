"""Read-only FastAPI application for AgentKit Console (P2 Local SQLite + P3 Server Mode)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import hashlib
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from agentkit_console.alerts import dispatch_alerts, send_via_sendrin
from agentkit_console.auth import (
    COOKIE_NAME,
    IAMConfig,
    build_authorize_url,
    exchange_code_for_user,
    sign_session,
    verify_session,
)
from agentkit_console.github_sync import (
    GitHubAppConfig,
    get_installation_token,
    list_installation_repos,
    submit_pr_decision,
    sync_github_repo,
    verify_github_signature,
)
from agentkit_console.hq import HQConfig, HQConnector, HQError, public_registration
from agentkit_console.ingest import MAX_PAYLOAD_BYTES, SlidingWindowRateLimiter, validate_ingest_payload, validate_mistakes
from agentkit_console.reader import (
    RepoConfig,
    build_portfolio_snapshot,
    is_hook_telemetry,
    read_coaching_file,
    read_discussion_file,
    read_tech_review_file,
    resolve_repo_configs,
)
from agentkit_console.store import DEFAULT_ORG_ID, HUMAN_ROLES, ConsoleStore

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(
    repo_paths: list[Path] | None = None,
    *,
    database_url: str | None = None,
    store: ConsoleStore | None = None,
    iam_config: IAMConfig | None = None,
    github_config: GitHubAppConfig | None = None,
    rate_limiter: SlidingWindowRateLimiter | None = None,
    hq_connector: HQConnector | None = None,
) -> FastAPI:
    db_url = database_url if database_url is not None else os.environ.get("DATABASE_URL", "").strip()
    active_store = store if store is not None else (ConsoleStore(db_url) if db_url else None)
    iam = iam_config if iam_config is not None else IAMConfig.from_env()
    gh_cfg = github_config if github_config is not None else GitHubAppConfig.from_env()
    if active_store is not None:
        if not iam.enabled and os.environ.get("AGENTKIT_ALLOW_NO_AUTH") != "1":
            raise RuntimeError(
                "Server mode requires IAM (set IAM_ISSUER and IAM_CLIENT_ID); "
                "refusing to start unauthenticated. AGENTKIT_ALLOW_NO_AUTH=1 overrides for local dev only."
            )
        if iam.enabled and iam_config is None and not os.environ.get("SESSION_SECRET"):
            raise RuntimeError("Server mode requires an explicit SESSION_SECRET (a random one would log everyone out on restart).")
    hq_cfg = HQConfig.from_env() if hq_connector is None else hq_connector.config
    hq = hq_connector or (HQConnector(hq_cfg) if hq_cfg is not None else None)
    if hq is not None and (active_store is None or not iam.enabled):
        raise RuntimeError("HQ registration requires authenticated server mode")
    limiter = rate_limiter if rate_limiter is not None else SlidingWindowRateLimiter()
    repo_configs: list[RepoConfig] = [] if active_store is not None else resolve_repo_configs(repo_paths or [])

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        task = None
        interval = int(os.environ.get("ALERT_INTERVAL_SECONDS", "300") or "0")
        if active_store is not None and interval > 0:
            async def _alert_loop():
                while True:
                    try:
                        dispatch_alerts(active_store)
                    except Exception:
                        pass
                    await asyncio.sleep(interval)
            task = asyncio.create_task(_alert_loop())
        try:
            yield
        finally:
            if task is not None:
                task.cancel()

    app = FastAPI(
        title="AgentKit Console (P3 Server Mode)" if active_store is not None else "AgentKit Console (P2 Local Mode)",
        description="Multi-repo control plane for AgentKit ecosystems: read-only local mode, IAM-protected server mode.",
        version="0.3.0",
        lifespan=_lifespan,
    )
    oauth_states: dict[str, float] = {}
    app.state.oauth_states = oauth_states
    oauth_state_ttl = 600.0
    oauth_state_max = 1000

    def _prune_oauth_states() -> None:
        cutoff = time.time() - oauth_state_ttl
        for key in [k for k, ts in oauth_states.items() if ts < cutoff]:
            oauth_states.pop(key, None)
        while len(oauth_states) >= oauth_state_max:
            oauth_states.pop(next(iter(oauth_states)), None)

    def _bearer_token(request: Request) -> str:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return ""

    @app.middleware("http")
    async def _auth_guard(request: Request, call_next):
        path = request.url.path
        if path == "/api/health" or path.startswith("/auth/") or path.startswith("/static/"):
            return await call_next(request)
        if path in {"/api/v1/ingest", "/api/webhooks/github"} or path.startswith("/api/v1/inbox"):
            return await call_next(request)
        # Write-only ingest tokens must never read console data.
        raw_tok = _bearer_token(request)
        if raw_tok and active_store is not None and active_store.authenticate_ingest_token(raw_tok) is not None:
            return JSONResponse({"detail": "Write-only ingest token cannot access read endpoints"}, status_code=403)
        if iam.enabled:
            user = verify_session(request.cookies.get(COOKIE_NAME), iam.session_secret)
            if not user:
                if path.startswith("/api/"):
                    return JSONResponse({"detail": "Authentication required"}, status_code=401)
                return RedirectResponse(url="/auth/login", status_code=302)
            request.state.user = user
            if active_store is not None:
                email = str(user.get("email") or "").strip().lower()
                is_def_owner = user.get("role") == "owner" or (email and email in iam.owner_emails)
                db_user, orgs = active_store.ensure_user_and_workspace(
                    iam_sub=str(user.get("sub") or ""),
                    email=email or f"{user.get('sub', 'user')}@local",
                    name=str(user.get("name") or email or "User"),
                    is_default_owner=bool(is_def_owner),
                )
                req_org = (
                    request.headers.get("x-org-id")
                    or request.query_params.get("org_id")
                    or request.cookies.get("agentkit_active_org")
                    or ""
                ).strip()
                if req_org:
                    active_org = next((o for o in orgs if o["org_id"] == req_org), None)
                    if not active_org:
                        return JSONResponse({"detail": "Not a member of this workspace"}, status_code=403)
                else:
                    active_org = orgs[0]
                request.state.db_user = db_user
                request.state.orgs = orgs
                request.state.active_org = active_org
                request.state.org_role = active_org["role"]
        return await call_next(request)

    def _active_org_id(request: Request | None = None) -> str:
        if request is not None:
            org = getattr(request.state, "active_org", None)
            if org:
                return str(org["org_id"])
        return DEFAULT_ORG_ID

    def _snapshot(
        repo: str | None = None,
        role: str | None = None,
        stage: str | None = None,
        cat: str | None = None,
        rule: str | None = None,
        q: str | None = None,
        request: Request | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if active_store is not None:
            oid = _active_org_id(request)
            full = active_store.build_server_snapshot(org_id=oid)
            filtered = active_store.build_server_snapshot(
                org_id=oid,
                repo_filter=repo or "",
                role_filter=role or "",
                stage_filter=stage or "",
                cat_filter=cat or "",
                rule_filter=rule or "",
                search_filter=q or "",
            )
            return full, filtered
        full = build_portfolio_snapshot(repo_configs)
        target_cfgs = [r for r in repo_configs if r.repo_id == repo or r.name == repo or r.product_name == repo] if repo else repo_configs
        filtered = build_portfolio_snapshot(
            target_cfgs,
            role_filter=role or "",
            stage_filter=stage or "",
            cat_filter=cat or "",
            rule_filter=rule or "",
            search_filter=q or "",
        )
        return full, filtered

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        if active_store is not None:
            # Public (container healthcheck): never expose projects, orgs or owners here.
            return {"status": "ok"}
        return {
            "status": "ok",
            "mode": "read-only-local-sqlite",
            "repos": [{"repo_id": r.repo_id, "name": r.product_name, "path": str(r.path)} for r in repo_configs],
        }

    @app.get("/auth/login")
    def auth_login():
        if not iam.enabled:
            return RedirectResponse(url="/", status_code=302)
        _prune_oauth_states()
        state = secrets.token_urlsafe(24)
        oauth_states[state] = time.time()
        return RedirectResponse(url=build_authorize_url(iam, state), status_code=302)

    @app.get("/auth/callback")
    def auth_callback(code: str = Query(...), state: str = Query(...)):
        issued = oauth_states.pop(state, None) if iam.enabled else None
        if issued is None or time.time() - issued > oauth_state_ttl:
            raise HTTPException(status_code=400, detail="Invalid OAuth state")
        user = exchange_code_for_user(iam, code)
        resp = RedirectResponse(url="/", status_code=302)
        resp.set_cookie(COOKIE_NAME, sign_session(user, iam.session_secret), httponly=True, samesite="lax", secure=True)
        return resp

    @app.post("/auth/logout")
    def auth_logout():
        resp = JSONResponse({"status": "ok"})
        resp.delete_cookie(COOKIE_NAME)
        return resp

    @app.get("/api/me")
    def me(request: Request) -> dict[str, Any]:
        user = getattr(request.state, "user", None)
        active_org = getattr(request.state, "active_org", None)
        orgs = getattr(request.state, "orgs", [])
        return {
            "authenticated": bool(user),
            "user": user,
            "iam_enabled": iam.enabled,
            "server_mode": active_store is not None,
            "orgs": orgs,
            "active_org": active_org,
            "org_role": getattr(request.state, "org_role", "admin" if not iam.enabled else "readonly"),
        }

    def _current_actor(request: Request) -> tuple[str, str, str]:
        user = getattr(request.state, "user", None)
        oid = _active_org_id(request)
        if user:
            dev_id = str(user.get("email") or user.get("name") or "user")
            org_role = str(getattr(request.state, "org_role", "") or user.get("role") or "member")
            if org_role == "owner":
                org_role = "admin"
            return dev_id, org_role, oid
        return "owner", "admin", oid

    def _require_admin(request: Request) -> tuple[str, str]:
        _, role, oid = _current_actor(request)
        if role != "admin":
            raise HTTPException(status_code=403, detail="Admin role required")
        return role, oid

    def _hq_enabled(oid: str) -> bool:
        return hq is not None and hq.config.org_id == oid

    def _agent_hq(oid: str) -> bool:
        return _hq_enabled(oid) and hq.config.registration_mode == "agent"

    def _agent_capable(request: Request) -> bool:
        return request.headers.get("x-hq-capability") == "agent-registration-v1"

    def _routed_meta(item: dict[str, Any]) -> bool:
        return active_store.hq_meta(item).get("registration_mode") == "agent"

    def _reported_eligible(meta: dict[str, Any]) -> bool:
        # This is only authenticated receiving-agent evidence, NOT a Jira/Sheets read.
        return (meta.get("registration_status") == "registered"
                and meta.get("placement") == "current" and meta.get("sprint_id")
                and meta.get("jira_key") and meta.get("task_id")
                and meta.get("reported_ready") is True and meta.get("reported_verified") is True)

    def _agent_item(item: dict[str, Any], token, request: Request) -> bool:
        return (_agent_hq(token.org_id) and _agent_capable(request)
                and token.role in {"admin","member"} and _routed_meta(item) and item["repo_id"] == token.repo_id
                and active_store.hq_meta(item).get("assigned_developer") == token.developer_id
                and hq.config.owners.get(active_store.hq_meta(item).get("owner")) == token.developer_id)

    def _require_hq_founder(request: Request, oid: str) -> None:
        if not _hq_enabled(oid):
            return
        actor, role, _ = _current_actor(request)
        if (not iam.enabled or role != "admin" or not hq
                or actor.strip().lower() != hq.config.founder_email.strip().lower()):
            raise HTTPException(status_code=403, detail="HQ founder authorization required")

    def _hq_item(item: dict[str, Any], *, fresh: bool = False) -> dict[str, Any]:
        result = {k: v for k, v in item.items() if k != "hq_meta_json"}
        meta = active_store.hq_meta(item)
        if _hq_enabled(item["org_id"]) or meta:
            if not _hq_enabled(item["org_id"]):
                meta["dispatch_allowed"] = False
            elif _routed_meta(item):
                meta["dispatch_allowed"] = bool(_agent_hq(item["org_id"])
                    and hq.config.owners.get(meta.get("owner")) == meta.get("assigned_developer")
                    and _reported_eligible(meta)
                    and (item["status"] == "in_progress" or (item["status"] == "needs_info" and not item["claimed_by"])))
            elif _agent_hq(item["org_id"]):
                meta["dispatch_allowed"] = False
            elif fresh:
                meta["dispatch_allowed"] = hq.eligible(item, meta)
            result["hq_registration"] = public_registration(meta)
            result["hq_feedback_status"] = meta.get("feedback_status", "not_reported")
        return result

    def _register_hq(item: dict[str, Any], actor: str) -> dict[str, Any]:
        oid, iid = item["org_id"], item["inbox_id"]
        meta = active_store.hq_meta(item)
        if not meta or hq is None or _agent_hq(oid) or _routed_meta(item):
            raise HTTPException(status_code=409, detail="No HQ registration exists for this item")
        if item["status"] not in {"needs_info", "queued"} or item["claimed_by"]:
            return item
        holder = secrets.token_hex(16)
        if not active_store.hq_lock(oid, holder):
            raise HTTPException(status_code=409, detail="Another HQ registration is running; retry with the same request ID")
        try:
            # Read after obtaining lock, so checkpoints from previous attempts survive.
            item = active_store.get_inbox_item(iid, org_id=oid)
            meta = active_store.hq_meta(item)
            def checkpoint(data):
                nonlocal meta
                meta = dict(data)
                active_store.save_hq_meta(iid, oid, meta)
            if meta.get("registration_status") == "registered":
                if meta.get("placement") == "future" and any(
                    s["id"] == meta.get("sprint_id") and s["state"] == "active" for s in hq.sprints()
                ):
                    meta["placement"] = "current"
                meta["dispatch_allowed"] = hq.eligible(item, meta)
            else:
                meta = hq.register(item, meta, checkpoint)
            note = "Jira and Tasks registration verified"
            if not meta.get("dispatch_allowed"):
                note += "; parked until an eligible current sprint and task readiness are verified"
            return active_store.finish_hq_registration(iid, oid, meta, note, actor)
        except HQError as e:
            meta.update(registration_status="failed", dispatch_allowed=False)
            return active_store.finish_hq_registration(iid, oid, meta, str(e), actor)
        finally:
            active_store.hq_unlock(oid, holder)

    def _sync_hq_progress(item: dict[str, Any]) -> dict[str, Any]:
        oid, iid = item["org_id"], item["inbox_id"]
        holder = secrets.token_hex(16)
        if not _hq_enabled(oid) or _agent_hq(oid) or _routed_meta(item) or not active_store.hq_lock(oid, holder):
            return item
        try:
            current = active_store.get_inbox_item(iid, org_id=oid)
            meta = active_store.hq_meta(current)
            try:
                hq.report_progress(current, meta)
                meta["feedback_status"] = "synced"
            except HQError:
                meta["feedback_status"] = "failed"
            active_store.save_hq_meta(iid, oid, meta)
            return active_store.get_inbox_item(iid, org_id=oid) or current
        finally:
            active_store.hq_unlock(oid, holder)

    @app.get("/api/hq")
    def hq_overview(request: Request) -> dict[str, Any]:
        _, _, oid = _current_actor(request)
        if not _hq_enabled(oid):
            return {"enabled": False, "specialists": [], "schedules": {"source_status": "unavailable", "items": []}}
        return {"enabled": True, "specialists": active_store.hq_specialists(oid, hq.config.telemetry_repo),
                "schedules": hq.schedules()}

    @app.get("/api/hq/intake-options")
    def hq_options(request: Request) -> dict[str, Any]:
        _, _, oid = _current_actor(request)
        if not _hq_enabled(oid):
            return {"enabled": False, "sprints": [], "owners": []}
        _require_hq_founder(request, oid)
        if _agent_hq(oid):
            return {"enabled": True, "registration_mode": "agent", "sprints": [], "owners": sorted(hq.config.owners)}
        try:
            return {"enabled": True, "registration_mode": "direct", "sprints": hq.sprints(), "owners": sorted(hq.config.owners)}
        except HQError as e:
            raise HTTPException(status_code=503, detail=str(e)) from None

    @app.post("/api/orgs")
    async def create_org_endpoint(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Orgs API is only enabled in server mode")
        db_user = getattr(request.state, "db_user", None)
        if not db_user:
            raise HTTPException(status_code=401, detail="Authentication required")
        body = await request.json()
        name = str((body or {}).get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Workspace name is required")
        org = active_store.create_org(db_user["user_id"], name)
        resp = JSONResponse({"org": org})
        resp.set_cookie("agentkit_active_org", org["org_id"], httponly=True, samesite="lax")
        return resp

    @app.post("/api/orgs/switch")
    async def switch_org_endpoint(request: Request):
        if active_store is None:
            raise HTTPException(status_code=404, detail="Orgs API is only enabled in server mode")
        orgs = getattr(request.state, "orgs", [])
        body = await request.json()
        org_id = str((body or {}).get("org_id") or "").strip()
        target = next((o for o in orgs if o["org_id"] == org_id), None)
        if not target:
            raise HTTPException(status_code=403, detail="Not a member of this workspace")
        resp = JSONResponse({"active_org": target})
        resp.set_cookie("agentkit_active_org", target["org_id"], httponly=True, samesite="lax")
        return resp

    @app.get("/api/orgs/members")
    def list_org_members_endpoint(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Orgs API is only enabled in server mode")
        _, role, oid = _current_actor(request)
        members = active_store.list_org_members(oid)
        invites = active_store.list_invites(oid) if role == "admin" else []
        return {"org_id": oid, "members": members, "invites": invites}

    @app.post("/api/orgs/invites")
    async def create_invite_endpoint(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Orgs API is only enabled in server mode")
        _, oid = _require_admin(request)
        dev_id, _, _ = _current_actor(request)
        body = await request.json()
        email = str((body or {}).get("email") or "").strip().lower()
        role = str((body or {}).get("role") or "member").strip().lower()
        if not email or role not in HUMAN_ROLES:
            raise HTTPException(status_code=400, detail="Valid email and role (admin|member|readonly) required")
        raw_tok, inv = active_store.create_invite(oid, email, role, dev_id)
        return {"invite_token": raw_tok, "invite": inv}

    @app.post("/api/orgs/invites/accept")
    async def accept_invite_endpoint(request: Request):
        if active_store is None:
            raise HTTPException(status_code=404, detail="Orgs API is only enabled in server mode")
        db_user = getattr(request.state, "db_user", None)
        if not db_user:
            raise HTTPException(status_code=401, detail="Authentication required")
        body = await request.json()
        raw_tok = str((body or {}).get("token") or "").strip()
        res = active_store.accept_invite(raw_tok, db_user["user_id"], db_user["email"])
        if not res:
            raise HTTPException(status_code=400, detail="Invalid, expired, or mismatched invite token")
        resp = JSONResponse({"accepted": True, **res})
        resp.set_cookie("agentkit_active_org", res["org_id"], httponly=True, samesite="lax")
        return resp

    @app.patch("/api/orgs/members/{user_id}")
    async def update_member_role_endpoint(user_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Orgs API is only enabled in server mode")
        _, oid = _require_admin(request)
        body = await request.json()
        role = str((body or {}).get("role") or "").strip().lower()
        try:
            ok = active_store.update_member_role(oid, user_id, role)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not ok:
            raise HTTPException(status_code=404, detail="Member not found")
        return {"updated": True, "user_id": user_id, "role": role}

    @app.delete("/api/orgs/members/{user_id}")
    def remove_member_endpoint(user_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Orgs API is only enabled in server mode")
        _, oid = _require_admin(request)
        try:
            ok = active_store.remove_member(oid, user_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not ok:
            raise HTTPException(status_code=404, detail="Member not found")
        return {"removed": True, "user_id": user_id}

    @app.post("/api/projects")
    async def create_project_endpoint(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Projects API is only enabled in server mode")
        _, oid = _require_admin(request)
        dev_id, _, _ = _current_actor(request)
        body = await request.json()
        repo_id = str((body or {}).get("repo_id") or "").strip()
        if not repo_id:
            raise HTTPException(status_code=400, detail="repo_id is required")
        display_name = str((body or {}).get("display_name") or repo_id).strip()
        product_name = str((body or {}).get("product_name") or display_name).strip()
        profile = str((body or {}).get("profile") or "standard").strip().lower()
        existing = next((p for p in active_store.list_projects() if p["repo_id"] == repo_id), None)
        if existing and existing["org_id"] != oid:
            raise HTTPException(status_code=403, detail="repo_id is already used by another workspace")
        proj = active_store.upsert_project(repo_id, display_name, product_name, profile, dev_id, org_id=oid)
        raw_tok, tok_rec = active_store.create_token(repo_id, dev_id, role="admin", org_id=oid)
        return {"project": proj, "ingest_token": raw_tok, "token_record": tok_rec}

    @app.delete("/api/projects/{repo_id}")
    def delete_project_endpoint(repo_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Projects API is only enabled in server mode")
        _, oid = _require_admin(request)
        if not active_store.delete_project(oid, repo_id):
            raise HTTPException(status_code=404, detail="Project not found")
        return {"deleted": True, "repo_id": repo_id}

    @app.get("/api/github/status")
    def github_status(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="GitHub sync is only enabled in server mode")
        _, role, oid = _current_actor(request)
        installs = active_store.list_github_installations(oid)
        install_url = (
            f"https://github.com/apps/{gh_cfg.app_slug}/installations/new?state={oid}"
            if gh_cfg.app_slug and role == "admin"
            else ""
        )
        return {
            "configured": gh_cfg.enabled,
            "app_slug": gh_cfg.app_slug,
            "install_url": install_url,
            "installations": installs,
        }

    @app.get("/api/github/callback")
    def github_callback(
        request: Request,
        installation_id: str = Query(...),
        state: str = Query(default=""),
    ):
        if active_store is None:
            raise HTTPException(status_code=404, detail="GitHub sync is only enabled in server mode")
        _, oid = _require_admin(request)
        target_org = state or oid
        orgs = getattr(request.state, "orgs", [])
        if iam.enabled and not any(o["org_id"] == target_org and o["role"] == "admin" for o in orgs):
            raise HTTPException(status_code=403, detail="Admin role required for target workspace")
        active_store.upsert_github_installation(str(installation_id), target_org)
        if gh_cfg.enabled:
            try:
                tok = get_installation_token(gh_cfg, str(installation_id))
                for repo_item in list_installation_repos(tok)[:10]:
                    sync_github_repo(active_store, org_id=target_org, full_name=repo_item["full_name"], github_token=tok)
            except Exception:
                pass
        return RedirectResponse(url="/", status_code=302)

    @app.get("/api/github/repos")
    def github_repos(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="GitHub sync is only enabled in server mode")
        _, oid = _require_admin(request)
        if not gh_cfg.enabled:
            raise HTTPException(status_code=400, detail="GitHub App is not configured")
        installs = active_store.list_github_installations(oid)
        if not installs:
            return {"repos": []}
        tok = get_installation_token(gh_cfg, installs[0]["installation_id"])
        repos_list = list_installation_repos(tok)
        return {"repos": [{"full_name": r["full_name"], "name": r["name"], "private": r.get("private", False)} for r in repos_list]}

    @app.post("/api/github/connect-repo")
    async def github_connect_repo(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="GitHub sync is only enabled in server mode")
        _, oid = _require_admin(request)
        if not gh_cfg.enabled:
            raise HTTPException(status_code=400, detail="GitHub App is not configured")
        body = await request.json()
        full_name = str((body or {}).get("full_name") or "").strip()
        if "/" not in full_name:
            raise HTTPException(status_code=400, detail="full_name (owner/repo) is required")
        installs = active_store.list_github_installations(oid)
        if not installs:
            raise HTTPException(status_code=400, detail="No GitHub App installation connected to this workspace")
        tok = get_installation_token(gh_cfg, installs[0]["installation_id"])
        res = sync_github_repo(active_store, org_id=oid, full_name=full_name, github_token=tok)
        return {"status": "ok", **res}

    @app.post("/api/github/sync")
    async def github_sync_now(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="GitHub sync is only enabled in server mode")
        _, oid = _require_admin(request)
        if not gh_cfg.enabled:
            raise HTTPException(status_code=400, detail="GitHub App is not configured")
        body = await request.json()
        repo_id = str((body or {}).get("repo_id") or "").strip()
        projects = active_store.list_projects(org_id=oid)
        targets = [p for p in projects if p.get("github_repo_full_name") and (not repo_id or p["repo_id"] == repo_id)]
        installs = active_store.list_github_installations(oid)
        if not installs:
            raise HTTPException(status_code=400, detail="No GitHub App installation connected to this workspace")
        tok = get_installation_token(gh_cfg, installs[0]["installation_id"])
        synced = [sync_github_repo(active_store, org_id=oid, full_name=p["github_repo_full_name"], github_token=tok, repo_id=p["repo_id"]) for p in targets]
        return {"status": "ok", "synced": synced}

    @app.post("/api/webhooks/github")
    async def github_webhook(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="GitHub webhook is only enabled in server mode")
        body = await request.body()
        sig = request.headers.get("x-hub-signature-256")
        if not verify_github_signature(body, sig, gh_cfg.webhook_secret):
            raise HTTPException(status_code=401, detail="Invalid GitHub webhook signature")
        event_name = request.headers.get("x-github-event", "")
        payload = json.loads(body.decode("utf-8"))
        inst_id = str((payload.get("installation") or {}).get("id") or "")
        repo_full = str((payload.get("repository") or {}).get("full_name") or "")
        if event_name == "installation" and payload.get("action") == "created" and inst_id:
            login = str(((payload.get("installation") or {}).get("account") or {}).get("login") or "")
            active_store.upsert_github_installation(inst_id, DEFAULT_ORG_ID, account_login=login)
            return {"status": "ok", "event": "installation"}
        if inst_id and repo_full and event_name in {"push", "pull_request", "check_suite", "check_run"}:
            inst = active_store.get_github_installation_by_id(inst_id)
            if inst and gh_cfg.enabled:
                tok = get_installation_token(gh_cfg, inst_id)
                res = sync_github_repo(active_store, org_id=inst["org_id"], full_name=repo_full, github_token=tok)
                return {"status": "ok", "event": event_name, **res}
        return {"status": "ignored", "event": event_name}

    @app.get("/api/approvals/audit")
    def approvals_audit(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Approvals audit is only enabled in server mode")
        _, _, oid = _current_actor(request)
        return {"audit": active_store.list_approval_audit(org_id=oid)}

    @app.post("/api/approvals")
    async def submit_approval(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="UI approvals are only enabled in server mode")
        role, oid = _require_admin(request)
        _require_hq_founder(request, oid)
        dev_id, _, _ = _current_actor(request)
        body = await request.json()
        repo_id = str((body or {}).get("repo_id") or "").strip()
        task_id = str((body or {}).get("task_id") or "").strip()
        action = str((body or {}).get("action") or "").strip()
        reason = str((body or {}).get("reason") or "").strip()
        merge = bool((body or {}).get("merge", False))
        if _hq_enabled(oid) and merge:
            raise HTTPException(status_code=403, detail="HQ Console cannot merge; reviewed owner release is separate")
        if not repo_id or not task_id or action not in {"approve", "request_changes"}:
            raise HTTPException(status_code=400, detail="repo_id, task_id, and action (approve|request_changes) required")

        proj = next((p for p in active_store.list_projects(org_id=oid) if p["repo_id"] == repo_id), None)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found in active workspace")

        task_row = next((t for t in active_store.list_synced_tasks(org_id=oid) if t["repo_id"] == repo_id and t["task_id"] == task_id), None)
        pr_number = (body or {}).get("pr_number") or (task_row.get("pr_number") if task_row else None)
        commit_sha = str((body or {}).get("commit_sha") or (task_row.get("head_sha") if task_row else "") or "")
        risk_level = str((task_row.get("risk") if task_row else "") or (body or {}).get("risk") or "Medium")

        gh_status = "recorded_local"
        full_name = proj.get("github_repo_full_name") or ""
        if full_name and pr_number and gh_cfg.enabled:
            installs = active_store.list_github_installations(oid)
            if not installs:
                raise HTTPException(status_code=400, detail="No GitHub App installation linked to this workspace")
            tok = get_installation_token(gh_cfg, installs[0]["installation_id"])
            res = submit_pr_decision(
                github_token=tok,
                full_name=full_name,
                pr_number=int(pr_number),
                action=action,
                commit_sha=commit_sha,
                reason=reason,
                merge=merge,
            )
            gh_status = res["github_status"]

        audit = active_store.record_approval_audit(
            org_id=oid,
            repo_id=repo_id,
            task_id=task_id,
            pr_number=int(pr_number) if pr_number else None,
            commit_sha=commit_sha,
            action=action,
            risk_level=risk_level,
            actor_email=dev_id,
            actor_role=role,
            reason=reason,
            github_status=gh_status,
        )
        if not _hq_enabled(oid):
            send_via_sendrin(
                f"{task_id} ({repo_id}): {action}",
                f"Actor: {dev_id} ({role}) | GitHub: {gh_status}" + (f" | {reason}" if reason else ""),
                "info",
                idempotency_key=f"approval-{audit['audit_id']}",
            )
        return {"status": "ok", "audit": audit}

    # ---- CEO Feature Inbox Queue (UI + Agent Pickup) ----

    @app.get("/api/inbox")
    def list_inbox_ui(
        request: Request,
        repo: str = Query(default=""),
        status: str = Query(default=""),
    ) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Inbox is only enabled in server mode")
        _, _, oid = _current_actor(request)
        return {"items": [_hq_item(i) for i in active_store.list_inbox_items(org_id=oid, repo_id=repo, status=status)]}

    @app.post("/api/inbox")
    async def create_inbox_ui(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Inbox is only enabled in server mode")
        _, oid = _require_admin(request)
        dev_id, _, _ = _current_actor(request)
        body = await request.json()
        repo_id = str((body or {}).get("repo_id") or "").strip()
        title = str((body or {}).get("title") or "").strip()
        requirement = str((body or {}).get("requirement") or (body or {}).get("description") or "").strip()
        priority = str((body or {}).get("priority") or "normal").strip().lower()
        priority_map = {"critical": "urgent", "medium": "normal"}
        priority = priority_map.get(priority, priority)
        if not repo_id or not title or not requirement:
            raise HTTPException(status_code=400, detail="repo_id, title, and requirement are required")
        if priority not in {"low", "normal", "high", "urgent"}:
            priority = "normal"
        proj = next((p for p in active_store.list_projects(org_id=oid) if p["repo_id"] == repo_id), None)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found in active workspace")
        if _hq_enabled(oid):
            _require_hq_founder(request, oid)
            request_id = str((body or {}).get("request_id") or "")
            placement = str((body or {}).get("placement") or "")
            sprint_id = str((body or {}).get("sprint_id") or "")
            owner = str((body or {}).get("owner") or "")
            if ((body or {}).get("internal_only") is not True or len(title) > 255 or len(requirement) > 10000
                    or not re.fullmatch(r"[a-fA-F0-9-]{16,64}", request_id)
                    or placement not in {"backlog", "current", "future"}
                    or (placement == "backlog" and sprint_id)
                    or (sprint_id and (len(sprint_id)>32 or not sprint_id.isascii() or sprint_id == "0"))
                    or (placement != "backlog" and not sprint_id.isdecimal() and not (_agent_hq(oid) and placement == "current" and not sprint_id))
                    or owner not in hq.config.owners):
                raise HTTPException(status_code=400, detail="HQ requires internal-work confirmation, request ID, placement, selected sprint and authorized owner")
            try:
                item = active_store.create_hq_inbox(org_id=oid, request_id=request_id, repo_id=repo_id,
                    title=title, requirement=requirement, priority=priority, created_by=dev_id,
                    placement=placement, sprint_id=sprint_id, owner=owner,
                    registration_mode=hq.config.registration_mode,
                    assigned_developer=hq.config.owners[owner] if _agent_hq(oid) else "")
            except ValueError as e:
                raise HTTPException(status_code=409, detail=str(e)) from None
            # Registration involves external bounded HTTP calls; keep the async server responsive.
            if not _agent_hq(oid):
                item = await asyncio.to_thread(_register_hq, item, dev_id)
            return {"status": "ok", "item": _hq_item(item)}
        item = active_store.create_inbox_item(
            org_id=oid, repo_id=repo_id, title=title, requirement=requirement, priority=priority, created_by=dev_id,
        )
        return {"status": "ok", "item": _hq_item(item)}

    @app.post("/api/inbox/{inbox_id}/reply")
    async def reply_inbox_ui(inbox_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Inbox is only enabled in server mode")
        _, oid = _require_admin(request)
        dev_id, _, _ = _current_actor(request)
        body = await request.json()
        _require_hq_founder(request, oid)
        note = str((body or {}).get("note") or "").strip()
        if not note:
            raise HTTPException(status_code=400, detail="note is required")
        existing = active_store.get_inbox_item(inbox_id, org_id=oid)
        if existing and active_store.hq_meta(existing) and not _hq_enabled(oid):
            raise HTTPException(status_code=409, detail="HQ integration unavailable; registered task blocked")
        if existing and _routed_meta(existing):
            if not _agent_hq(oid) or not existing["claimed_by"] or not _reported_eligible(active_store.hq_meta(existing)):
                raise HTTPException(status_code=409, detail="Routed task not claimed and reported ready")
        elif _hq_enabled(oid):
            if _agent_hq(oid) or not existing or not existing["claimed_by"] or not hq.eligible(existing, active_store.hq_meta(existing)):
                raise HTTPException(status_code=409, detail="HQ task not claimed and currently eligible")
        item = active_store.update_inbox_status(inbox_id, org_id=oid, status="in_progress", note=f"CEO reply: {note}", role="admin", actor=dev_id)
        if not item:
            raise HTTPException(status_code=404, detail="Inbox item not found")
        return {"status": "ok", "item": _hq_item(item)}

    @app.post("/api/inbox/{inbox_id}/requeue")
    async def requeue_inbox_ui(inbox_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Inbox is only enabled in server mode")
        _, oid = _require_admin(request)
        dev_id, _, _ = _current_actor(request)
        _require_hq_founder(request, oid)
        existing = active_store.get_inbox_item(inbox_id, org_id=oid)
        if existing and active_store.hq_meta(existing) and not _hq_enabled(oid):
            raise HTTPException(status_code=409, detail="HQ integration unavailable; registered task blocked")
        if _hq_enabled(oid):
            if not existing:
                raise HTTPException(status_code=404, detail="Inbox item not found")
            if not active_store.hq_meta(existing):
                raise HTTPException(status_code=409, detail="Legacy unregistered task cannot enter HQ dispatch")
            if existing["claimed_by"]:
                raise HTTPException(status_code=409, detail="Claimed HQ item requires explicit reconciliation; cannot requeue automatically")
            if _routed_meta(existing):
                if not _agent_hq(oid):
                    raise HTTPException(status_code=409, detail="Routed registration mode unavailable")
                meta = active_store.hq_meta(existing)
                if meta.get("lease_until", 0) > time.time():
                    raise HTTPException(status_code=409, detail="Receiving agent registration lease is active")
                meta.update(registration_status="pending", dispatch_allowed=False, reported_ready=False, reported_verified=False)
                for key in ("lease_digest", "lease_token_id", "lease_until", "last_report_token_id",
                            "last_report_lease_digest", "last_report_digest"):
                    meta.pop(key, None)
                item = active_store.cas_agent_registration(existing, meta, actor=dev_id, actor_role="admin", note="Registration retry requested by founder")
                if not item:
                    raise HTTPException(status_code=409, detail="Registration changed; retry")
            elif _agent_hq(oid):
                raise HTTPException(status_code=409, detail="Legacy request cannot enter routed mode")
            else:
                item = await asyncio.to_thread(_register_hq, existing, dev_id)
            return {"status": "ok", "item": _hq_item(item)}
        item = active_store.requeue_inbox_item(inbox_id, org_id=oid, actor=dev_id)
        if not item:
            raise HTTPException(status_code=404, detail="Inbox item not found")
        return {"status": "ok", "item": _hq_item(item)}

    @app.get("/api/inbox/{inbox_id}/events")
    def list_inbox_events_ui(inbox_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Inbox is only enabled in server mode")
        _, _, oid = _current_actor(request)
        return {"events": active_store.list_inbox_events(inbox_id, org_id=oid)}

    def _routed_token(request: Request):
        if active_store is None:
            raise HTTPException(status_code=404, detail="Inbox server mode required")
        token = active_store.authenticate_ingest_token(_bearer_token(request))
        if token is None:
            raise HTTPException(status_code=401, detail="Invalid or revoked ingest token")
        if not _agent_hq(token.org_id) or not _agent_capable(request):
            raise HTTPException(status_code=409, detail="Compatible routed registration mode required")
        if token.role not in {"admin", "member"}:
            raise HTTPException(status_code=403, detail="Receiving agent must have a writable membership token")
        return token

    def _routed_existing(inbox_id: str, request: Request, token):
        item = active_store.get_inbox_item(inbox_id, org_id=token.org_id)
        if not item or not _agent_item(item, token, request):
            raise HTTPException(status_code=404, detail="Assigned routed request not found")
        return item

    @app.get("/api/v1/inbox/registration")
    def list_registrations(request: Request):
        token = _routed_token(request)
        rows = active_store.list_inbox_items(org_id=token.org_id, repo_id=token.repo_id, status="needs_info")
        items = []
        for item in rows:
            meta = active_store.hq_meta(item)
            if (_agent_item(item, token, request) and not item["claimed_by"]
                    and meta.get("registration_status") == "pending"
                    and meta.get("lease_until", 0) <= time.time()):
                items.append(_hq_item(item))
        return {"repo_id": token.repo_id, "items": items}

    @app.post("/api/v1/inbox/{inbox_id}/registration/claim")
    def claim_registration(inbox_id: str, request: Request):
        token = _routed_token(request)
        item = _routed_existing(inbox_id, request, token)
        meta = active_store.hq_meta(item)
        if (item["status"] != "needs_info" or item["claimed_by"]
                or meta.get("registration_status") != "pending"
                or meta.get("lease_until", 0) > time.time()):
            raise HTTPException(status_code=409, detail="Registration is already leased or recorded")
        lease = "lease_" + secrets.token_urlsafe(32)
        holder = hashlib.sha256(lease.encode()).hexdigest()
        # Shared Tasks has no atomic row-allocation CAS. Keep one durable
        # workspace registration writer through the external connector lease.
        if not active_store.hq_lock(token.org_id, holder):
            raise HTTPException(status_code=409, detail="Another workspace registration lease is active; retry later")
        try:
            # Advertise a slightly shorter lease than the underlying lock so
            # a report cannot outlive the workspace writer lock.
            meta.update(lease_digest=holder, lease_token_id=token.token_id,
                        lease_until=time.time() + 1770)
            updated = active_store.cas_agent_registration(item, meta, actor=token.developer_id,
                                                           note="Registration-only lease; work not authorized")
            if not updated:
                raise HTTPException(status_code=409, detail="Registration already leased")
        except Exception:
            active_store.hq_unlock(token.org_id, holder)
            raise
        return {"status": "ok", "item": _hq_item(updated), "lease_id": lease}

    @app.post("/api/v1/inbox/{inbox_id}/registration/report")
    async def report_registration(inbox_id: str, request: Request):
        token = _routed_token(request)
        item = _routed_existing(inbox_id, request, token)
        meta = active_store.hq_meta(item)
        try:
            raw = await request.body()
            if len(raw) > 16384:
                raise ValueError("Registration evidence too large")
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            raise HTTPException(status_code=400, detail="Malformed registration JSON") from None
        if not isinstance(body, dict) or set(body) - {
                "lease_id","registration_status","placement","sprint_id","jira_key","task_id","ready","verified"}:
            raise HTTPException(status_code=400, detail="Registration evidence must contain only supported fields")
        lease = body.get("lease_id")
        state, placement, sprint = body.get("registration_status"), body.get("placement"), body.get("sprint_id", "")
        jira, task = body.get("jira_key", ""), body.get("task_id", "")
        ready, verified = body.get("ready"), body.get("verified")
        if (not isinstance(lease,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}",lease)
                or not isinstance(state,str) or state not in {"registered","failed"}
                or not isinstance(placement,str) or placement != meta.get("placement")
                or type(ready) is not bool or type(verified) is not bool
                or not isinstance(sprint,str) or not isinstance(jira,str) or not isinstance(task,str)
                or len(sprint)>32 or len(jira)>100 or len(task)>100
                or (jira and not re.fullmatch(r"[A-Z][A-Z0-9_]*-[1-9][0-9]*",jira))
                or (task and not re.fullmatch(r"[A-Za-z0-9_-]+",task))
                or (sprint and (not sprint.isdecimal() or not sprint.isascii() or sprint=="0"))
                or (placement == "backlog" and sprint)
                or (sprint and meta.get("requested_sprint_id") and sprint != meta["requested_sprint_id"])):
            raise HTTPException(status_code=400, detail="Malformed receiving-agent registration evidence")
        if state == "registered" and (not verified or not jira or not task or (placement != "backlog" and not sprint)):
            raise HTTPException(status_code=400, detail="Missing or mismatched registration evidence")
        if state == "failed" and (ready or verified):
            raise HTTPException(status_code=400, detail="Failed registration cannot claim readiness or verification")

        # Store only digests, never raw lease or full report. A lost response can
        # be replayed only by the same still-authenticated token with the same
        # last accepted lease and evidence. A new founder retry invalidates it.
        holder = hashlib.sha256(lease.encode()).hexdigest()
        digest = hashlib.sha256(json.dumps({"registration_status":state,"placement":placement,
            "sprint_id":sprint,"jira_key":jira,"task_id":task,"ready":ready,"verified":verified},
            sort_keys=True,separators=(",",":")).encode()).hexdigest()
        def replay():
            latest = active_store.get_inbox_item(inbox_id, org_id=token.org_id)
            if not latest or not _agent_item(latest,token,request):
                return None
            recorded = active_store.hq_meta(latest)
            if (recorded.get("registration_status") in {"registered","failed"}
                    and recorded.get("last_report_token_id") == token.token_id
                    and secrets.compare_digest(recorded.get("last_report_lease_digest",""),holder)
                    and secrets.compare_digest(recorded.get("last_report_digest",""),digest)):
                return {"status":"ok","item":_hq_item(latest)}
            return None

        if (meta.get("registration_status") != "pending" or item["status"] != "needs_info"
                or item["claimed_by"] or meta.get("lease_token_id") != token.token_id
                or meta.get("lease_until",0) <= time.time()
                or not secrets.compare_digest(meta.get("lease_digest",""),holder)):
            result = replay()
            if result:
                return result
            raise HTTPException(status_code=409, detail="Invalid or expired registration lease")

        # Preserve identities on failure/retry; do not free a previously observed
        # Jira or Tasks ID for another request. A mismatch requires reconciliation,
        # not automatic rebinding by a receiving agent or founder retry.
        if ((jira and meta.get("jira_key") and jira != meta["jira_key"])
                or (task and meta.get("task_id") and task != meta["task_id"])):
            raise HTTPException(status_code=409, detail="Registration identity changed; founder reconciliation required")
        if not active_store.hq_lock_owned(token.org_id, holder):
            result = replay()
            if result:
                return result
            raise HTTPException(status_code=409, detail="Workspace registration lease expired; reconcile before retry")
        for candidate in active_store.list_inbox_items(org_id=token.org_id):
            if candidate["inbox_id"] != inbox_id:
                previous = active_store.hq_meta(candidate)
                if ((jira and previous.get("jira_key") == jira) or
                        (task and previous.get("task_id") == task)):
                    raise HTTPException(status_code=409, detail="Registration evidence already belongs to a different request")
        # A partial receipt reserves known IDs but never permits work. Unknown
        # IDs omitted by a failed reporter do not erase existing reservations.
        if jira:
            meta["jira_key"] = jira
        if task:
            meta["task_id"] = task
        if state == "registered":
            meta["sprint_id"] = sprint
        meta.update(registration_status=state, reported_ready=(ready and state=="registered"),
                    reported_verified=(verified and state=="registered"), reported_at=int(time.time()),
                    dispatch_allowed=False, last_report_token_id=token.token_id,
                    last_report_lease_digest=holder, last_report_digest=digest)
        for key in ("lease_digest","lease_token_id","lease_until"):
            meta.pop(key,None)
        note = ("Receiving agent reported Jira and Tasks registration; local revalidation required"
                if state == "registered" else "Receiving agent registration failed; founder may request retry")
        updated = active_store.cas_agent_registration(item,meta,actor=token.developer_id,note=note)
        if not updated:
            result = replay()
            if result:
                return result
            raise HTTPException(status_code=409, detail="Registration changed; no report accepted")
        # Only successful CAS releases the workspace writer lock. A rejected
        # report retains the lease so the agent can correct evidence.
        active_store.hq_unlock(token.org_id, holder)
        return {"status":"ok","item":_hq_item(updated)}

    @app.get("/api/v1/inbox")
    def list_inbox_agent(request: Request, status: str = Query(default="queued")) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Inbox is only enabled in server mode")
        token = active_store.authenticate_ingest_token(_bearer_token(request))
        if token is None:
            raise HTTPException(status_code=401, detail="Invalid or revoked ingest token")
        if _agent_hq(token.org_id):
            if not _agent_capable(request):
                return {"repo_id": token.repo_id, "items": []}
            rows = active_store.list_inbox_items(org_id=token.org_id, repo_id=token.repo_id,
                           status="needs_info" if status=="queued" else status)
            items = []
            for i in rows:
                if not _agent_item(i, token, request):
                    continue
                if status == "queued" and not i["claimed_by"] and _reported_eligible(active_store.hq_meta(i)):
                    # Compatible workers only: a view, never a legacy queued database row.
                    items.append({**_hq_item(i), "status":"queued"})
                elif status == "in_progress" and i["claimed_by"] == token.developer_id:
                    items.append(_hq_item(i))
            return {"repo_id": token.repo_id, "items":items}
        rows = active_store.list_inbox_items(org_id=token.org_id, repo_id=token.repo_id, status=status)
        rows = [i for i in rows if not _routed_meta(i)]
        # An HQ runner may only resume/report its own existing claim. A repo token
        # from another developer cannot verify copied local feature state.
        if _hq_enabled(token.org_id):
            rows = [i for i in rows if i["status"] == "queued" or i["claimed_by"] == token.developer_id]
        items = [_hq_item(i, fresh=True) for i in rows]
        if status == "queued":
            items = [i for i in items if "hq_registration" not in i or i["hq_registration"]["dispatch_allowed"] is True]
        return {"repo_id": token.repo_id, "items": items}

    @app.post("/api/v1/inbox/{inbox_id}/claim")
    def claim_inbox_agent(inbox_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Inbox is only enabled in server mode")
        token = active_store.authenticate_ingest_token(_bearer_token(request))
        if token is None:
            raise HTTPException(status_code=401, detail="Invalid or revoked ingest token")
        existing = active_store.get_inbox_item(inbox_id, org_id=token.org_id)
        if not existing or existing["repo_id"] != token.repo_id:
            raise HTTPException(status_code=404, detail="Inbox item not found for this repo")
        meta = active_store.hq_meta(existing)
        if _agent_hq(token.org_id) or _routed_meta(existing):
            if (not _agent_item(existing,token,request) or existing["status"]!="needs_info"
                    or existing["claimed_by"] or not _reported_eligible(meta)):
                raise HTTPException(status_code=409, detail="Compatible claimant and receiving-agent readiness evidence required")
            claimed = active_store.cas_agent_registration(existing,meta,actor=token.developer_id,
                status="in_progress",note="Claimed by compatible receiving agent; local verification required")
            if not claimed:
                raise HTTPException(status_code=409, detail="Already claimed")
            return {"status":"ok","item":_hq_item(claimed)}
        if (_hq_enabled(token.org_id) or meta) and (not _hq_enabled(token.org_id) or not hq.eligible(existing, meta)):
            raise HTTPException(status_code=409, detail="HQ task registration or current-sprint readiness not verified")
        claimed = active_store.claim_inbox_item(inbox_id, org_id=token.org_id, repo_id=token.repo_id, claimed_by=token.developer_id)
        if not claimed:
            raise HTTPException(status_code=409, detail="Inbox item already claimed")
        return {"status": "ok", "item": _hq_item(claimed, fresh=True)}

    @app.post("/api/v1/inbox/{inbox_id}/status")
    async def update_inbox_agent(inbox_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Inbox is only enabled in server mode")
        token = active_store.authenticate_ingest_token(_bearer_token(request))
        if token is None:
            raise HTTPException(status_code=401, detail="Invalid or revoked ingest token")
        body = await request.json()
        new_status = str((body or {}).get("status") or "").strip()
        note = str((body or {}).get("note") or (body or {}).get("reason") or "").strip()
        role = str((body or {}).get("role") or "agent").strip()
        current = active_store.get_inbox_item(inbox_id, org_id=token.org_id)
        if current and active_store.hq_meta(current) and not _hq_enabled(token.org_id):
            raise HTTPException(status_code=409, detail="HQ integration unavailable; registered task blocked")
        if _agent_hq(token.org_id) or (current and _routed_meta(current)):
            if (not current or not _agent_item(current,token,request) or current["claimed_by"] != token.developer_id
                    or new_status=="queued"):
                raise HTTPException(status_code=403, detail="Only compatible authenticated claimant may report; no agent requeue")
        if _hq_enabled(token.org_id):
            if not current or current["repo_id"] != token.repo_id or current["claimed_by"] != token.developer_id:
                raise HTTPException(status_code=403, detail="Only the authenticated claimant can report HQ task progress")
            if new_status == "queued":
                raise HTTPException(status_code=403, detail="Agent cannot requeue or authorize HQ dispatch")
        if new_status in {"rejected", "needs_info"} and not note:
            raise HTTPException(status_code=400, detail="note/reason is required for rejected or needs_info")
        try:
            updated = active_store.update_inbox_status(
                inbox_id,
                org_id=token.org_id,
                repo_id=token.repo_id,
                status=new_status,
                note=note,
                role=role,
                actor=token.developer_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="Inbox item not found for this repo")
        if _agent_hq(token.org_id):
            active_meta = active_store.hq_meta(updated)
            active_meta["feedback_status"] = "receiving_agent_responsible"
            active_store.save_hq_meta(inbox_id,token.org_id,active_meta)
            updated = active_store.get_inbox_item(inbox_id,org_id=token.org_id) or updated
        elif _hq_enabled(token.org_id):
            active_meta = active_store.hq_meta(updated)
            active_meta["feedback_status"] = "pending"
            active_store.save_hq_meta(inbox_id, token.org_id, active_meta)
            updated = active_store.get_inbox_item(inbox_id, org_id=token.org_id) or updated
            updated = await asyncio.to_thread(_sync_hq_progress, updated)
        if not _hq_enabled(token.org_id) and new_status in {"rejected", "needs_info", "done"}:
            send_via_sendrin(
                f"Inbox {updated['title']} ({token.repo_id}): {new_status}",
                f"By {role} ({token.developer_id}): {note or 'Completed'}",
                "warning" if new_status in {"rejected", "needs_info"} else "info",
                idempotency_key=f"inbox-{inbox_id}-{new_status}",
            )
        return {"status": "ok", "item": _hq_item(updated, fresh=True)}

    @app.get("/api/tokens")
    def list_tokens(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Tokens API is only enabled in server mode")
        dev_id, role, oid = _current_actor(request)
        if role == "readonly":
            return {"tokens": []}
        rows = active_store.list_tokens(org_id=oid)
        if role != "admin":
            rows = [r for r in rows if r["developer_id"] == dev_id]
        return {"tokens": rows}

    @app.post("/api/tokens")
    async def create_token_endpoint(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Tokens API is only enabled in server mode")
        dev_id, actor_role, oid = _current_actor(request)
        if actor_role == "readonly":
            raise HTTPException(status_code=403, detail="Read-only members cannot create ingest tokens")
        body = await request.json()
        repo_id = str((body or {}).get("repo_id") or "").strip()
        if not repo_id:
            raise HTTPException(status_code=400, detail="repo_id is required")
        target_dev = str((body or {}).get("developer_id") or dev_id).strip()
        target_role = str((body or {}).get("role") or actor_role).strip()
        if actor_role != "admin":
            target_dev = dev_id
            target_role = actor_role
        if _agent_hq(oid) and target_dev != dev_id:
            _require_hq_founder(request, oid)
        try:
            raw_token, rec = active_store.create_token(repo_id, target_dev, role=target_role, org_id=oid)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="repo_id is already used by another workspace") from exc
        return {"token": raw_token, "record": rec}

    @app.post("/api/tokens/{token_id}/rotate")
    def rotate_token_endpoint(token_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Tokens API is only enabled in server mode")
        dev_id, actor_role, oid = _current_actor(request)
        if actor_role == "readonly":
            raise HTTPException(status_code=403, detail="Read-only members cannot rotate ingest tokens")
        existing = next((t for t in active_store.list_tokens(org_id=oid) if t["token_id"] == token_id), None)
        if not existing:
            raise HTTPException(status_code=404, detail="Token not found")
        if actor_role != "admin" and existing["developer_id"] != dev_id:
            raise HTTPException(status_code=403, detail="Cannot rotate another member's token")
        if _agent_hq(oid) and existing["developer_id"] != dev_id:
            _require_hq_founder(request, oid)
        res = active_store.rotate_token(token_id, org_id=oid)
        assert res is not None
        raw_token, rec = res
        return {"token": raw_token, "record": rec}

    @app.post("/api/tokens/{token_id}/revoke")
    def revoke_token_endpoint(token_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Tokens API is only enabled in server mode")
        dev_id, actor_role, oid = _current_actor(request)
        if actor_role == "readonly":
            raise HTTPException(status_code=403, detail="Read-only members cannot revoke ingest tokens")
        existing = next((t for t in active_store.list_tokens(org_id=oid) if t["token_id"] == token_id), None)
        if not existing:
            raise HTTPException(status_code=404, detail="Token not found")
        if actor_role != "admin" and existing["developer_id"] != dev_id:
            raise HTTPException(status_code=403, detail="Cannot revoke another member's token")
        if _agent_hq(oid) and existing["developer_id"] != dev_id:
            _require_hq_founder(request, oid)
        active_store.revoke_token(token_id, org_id=oid)
        return {"revoked": True, "token_id": token_id}

    @app.post("/api/v1/ingest")
    async def ingest(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Ingest API is only enabled in server mode")
        raw_tok = _bearer_token(request)
        token = active_store.authenticate_ingest_token(raw_tok)
        if token is None:
            raise HTTPException(status_code=401, detail="Invalid or revoked ingest token")
        body = await request.body()
        if len(body) > MAX_PAYLOAD_BYTES:
            raise HTTPException(status_code=413, detail=f"Payload exceeds {MAX_PAYLOAD_BYTES} bytes")
        if not limiter.allow(token.token_id):
            raise HTTPException(status_code=429, detail="Ingest rate limit exceeded")
        try:
            payload = json.loads(body.decode("utf-8"))
            events = validate_ingest_payload(payload)
            mistakes = validate_mistakes(payload)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        result = active_store.ingest_events(token, events)
        result["mistakes_accepted"] = active_store.ingest_mistakes(token, mistakes)
        return {"status": "ok", "repo_id": token.repo_id, "developer_id": token.developer_id, **result}

    @app.get("/api/overview")
    def overview(
        request: Request,
        repo: str | None = Query(default=None),
        role: str | None = Query(default=None),
        stage: str | None = Query(default=None),
        cat: str | None = Query(default=None),
        rule: str | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> dict[str, Any]:
        full, snap = _snapshot(repo, role, stage, cat, rule, q, request=request)
        return {
            "mode": snap["mode"],
            "overview": snap["overview"],
            "repos": full["repos"],
            "attention": snap["attention"],
            "alerts": snap["alerts"],
            "charts": snap["charts"],
            "agent_status_counts": snap["agent_status_counts"],
            "owner_activity": snap["owner_activity"],
        }

    @app.get("/api/repos")
    def repos(request: Request) -> dict[str, Any]:
        _, snap = _snapshot(request=request)
        return {"repos": snap["repos"]}

    @app.get("/api/tasks")
    def tasks(
        request: Request,
        repo: str | None = Query(default=None),
        role: str | None = Query(default=None),
        status: str | None = Query(default=None),
        risk: str | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> dict[str, Any]:
        _, snap = _snapshot(repo=repo, role=role, stage=status, q=q, request=request)
        rows = snap["tasks"]
        if risk:
            rows = [t for t in rows if t["risk"].lower() == risk.lower()]
        return {"tasks": rows}

    @app.get("/api/events")
    def events(
        request: Request,
        repo: str | None = Query(default=None),
        role: str | None = Query(default=None),
        include_hooks: bool = Query(default=False),
        limit: int = Query(default=250, ge=1, le=2000),
    ) -> dict[str, Any]:
        _, snap = _snapshot(repo=repo, role=role, request=request)
        rows = snap["events"]
        if not include_hooks:
            rows = [e for e in rows if not is_hook_telemetry(e["event_type"])]
        return {"events": rows[:limit], "total_matching": len(rows)}

    @app.get("/api/scorecard")
    def scorecard(
        request: Request,
        repo: str | None = Query(default=None),
        role: str | None = Query(default=None),
        cat: str | None = Query(default=None),
        rule: str | None = Query(default=None),
    ) -> dict[str, Any]:
        _, snap = _snapshot(repo=repo, role=role, cat=cat, rule=rule, request=request)
        return {
            "overview": snap["overview"],
            "scorecard": snap["scorecard"],
            "system_scorecard": snap["system_scorecard"],
            "system_meta": snap["system_meta"],
            "agent_status_counts": snap["agent_status_counts"],
            "owner_activity": snap["owner_activity"],
            "alerts": snap["alerts"],
            "guardrail_blocks": snap["guardrail_blocks"][:100],
            "enforcement_overrides": snap["enforcement_overrides"][:100],
        }

    @app.get("/api/mistakes")
    def mistakes(
        request: Request,
        repo: str | None = Query(default=None),
        role: str | None = Query(default=None),
        category: str | None = Query(default=None),
    ) -> dict[str, Any]:
        _, snap = _snapshot(repo=repo, role=role, cat=category, request=request)
        return {"mistakes": snap["mistakes"]}

    @app.get("/api/discussion")
    def discussion(repo: str = Query(...), name: str = Query(...)) -> dict[str, Any]:
        try:
            content = read_discussion_file(repo_configs, repo, name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if content is None:
            raise HTTPException(status_code=404, detail="Discussion not found")
        return {"repo": repo, "name": name, "content": content}

    @app.get("/api/coaching")
    def coaching(repo: str = Query(...), role: str = Query(...)) -> dict[str, Any]:
        try:
            content = read_coaching_file(repo_configs, repo, role)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if content is None:
            return {"repo": repo, "role": role, "content": ""}
        return {"repo": repo, "role": role, "content": content}

    @app.get("/api/tech-review")
    def tech_review(repo: str = Query(...), name: str = Query(...)) -> dict[str, Any]:
        try:
            content = read_tech_review_file(repo_configs, repo, name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if content is None:
            raise HTTPException(status_code=404, detail="Tech review not found")
        return {"repo": repo, "name": name, "content": content}

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    def index() -> FileResponse:
        dist_index = STATIC_DIR / "dist" / "index.html"
        if dist_index.is_file():
            return FileResponse(dist_index)
        return FileResponse(STATIC_DIR / "index.html")

    return app
