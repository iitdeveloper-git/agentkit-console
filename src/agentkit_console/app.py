"""Read-only FastAPI application for AgentKit Console (P2 Local SQLite + P3 Server Mode)."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from agentkit_console.auth import (
    COOKIE_NAME,
    IAMConfig,
    build_authorize_url,
    exchange_code_for_user,
    sign_session,
    verify_session,
)
from agentkit_console.ingest import MAX_PAYLOAD_BYTES, SlidingWindowRateLimiter, validate_ingest_payload
from agentkit_console.reader import (
    RepoConfig,
    build_portfolio_snapshot,
    is_hook_telemetry,
    read_coaching_file,
    read_discussion_file,
    read_tech_review_file,
    resolve_repo_configs,
)
from agentkit_console.store import ConsoleStore

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(
    repo_paths: list[Path] | None = None,
    *,
    database_url: str | None = None,
    store: ConsoleStore | None = None,
    iam_config: IAMConfig | None = None,
    rate_limiter: SlidingWindowRateLimiter | None = None,
) -> FastAPI:
    db_url = database_url if database_url is not None else os.environ.get("DATABASE_URL", "").strip()
    active_store = store if store is not None else (ConsoleStore(db_url) if db_url else None)
    iam = iam_config if iam_config is not None else IAMConfig.from_env()
    limiter = rate_limiter if rate_limiter is not None else SlidingWindowRateLimiter()
    repo_configs: list[RepoConfig] = [] if active_store is not None else resolve_repo_configs(repo_paths or [])
    app = FastAPI(
        title="AgentKit Console (P3 Server Mode)" if active_store is not None else "AgentKit Console (P2 Local Mode)",
        description="Read-only local & remote multi-repo control plane for AgentKit ecosystems.",
        version="0.3.0",
    )
    oauth_states: dict[str, float] = {}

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
        if path == "/api/v1/ingest":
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
        return await call_next(request)

    def _snapshot(
        repo: str | None = None,
        role: str | None = None,
        stage: str | None = None,
        cat: str | None = None,
        rule: str | None = None,
        q: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if active_store is not None:
            full = active_store.build_server_snapshot()
            filtered = active_store.build_server_snapshot(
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
            return {
                "status": "ok",
                "mode": "read-only-server-postgres" if active_store.is_postgres else "read-only-server-sqlite",
                "iam_enabled": iam.enabled,
                "repos": active_store.list_projects(),
            }
        return {
            "status": "ok",
            "mode": "read-only-local-sqlite",
            "repos": [{"repo_id": r.repo_id, "name": r.product_name, "path": str(r.path)} for r in repo_configs],
        }

    @app.get("/auth/login")
    def auth_login():
        if not iam.enabled:
            return RedirectResponse(url="/", status_code=302)
        state = secrets.token_urlsafe(24)
        oauth_states[state] = 1.0
        return RedirectResponse(url=build_authorize_url(iam, state), status_code=302)

    @app.get("/auth/callback")
    def auth_callback(code: str = Query(...), state: str = Query(...)):
        if not iam.enabled or state not in oauth_states:
            raise HTTPException(status_code=400, detail="Invalid OAuth state")
        oauth_states.pop(state, None)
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
        return {
            "authenticated": bool(user),
            "user": user,
            "iam_enabled": iam.enabled,
            "server_mode": active_store is not None,
        }

    def _current_actor(request: Request) -> tuple[str, str]:
        user = getattr(request.state, "user", None)
        if user:
            dev_id = str(user.get("email") or user.get("name") or "user")
            return dev_id, str(user.get("role") or "developer")
        return "owner", "owner"

    @app.get("/api/tokens")
    def list_tokens(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Tokens API is only enabled in server mode")
        dev_id, role = _current_actor(request)
        rows = active_store.list_tokens()
        if role != "owner":
            rows = [r for r in rows if r["developer_id"] == dev_id]
        return {"tokens": rows}

    @app.post("/api/tokens")
    async def create_token_endpoint(request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Tokens API is only enabled in server mode")
        dev_id, actor_role = _current_actor(request)
        body = await request.json()
        repo_id = str((body or {}).get("repo_id") or "").strip()
        if not repo_id:
            raise HTTPException(status_code=400, detail="repo_id is required")
        target_dev = str((body or {}).get("developer_id") or dev_id).strip()
        target_role = str((body or {}).get("role") or actor_role).strip()
        if actor_role != "owner":
            target_dev = dev_id
            target_role = actor_role
        raw_token, rec = active_store.create_token(repo_id, target_dev, role=target_role)
        return {"token": raw_token, "record": rec}

    @app.post("/api/tokens/{token_id}/rotate")
    def rotate_token_endpoint(token_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Tokens API is only enabled in server mode")
        dev_id, actor_role = _current_actor(request)
        existing = next((t for t in active_store.list_tokens() if t["token_id"] == token_id), None)
        if not existing:
            raise HTTPException(status_code=404, detail="Token not found")
        if actor_role != "owner" and existing["developer_id"] != dev_id:
            raise HTTPException(status_code=403, detail="Cannot rotate another developer's token")
        res = active_store.rotate_token(token_id)
        assert res is not None
        raw_token, rec = res
        return {"token": raw_token, "record": rec}

    @app.post("/api/tokens/{token_id}/revoke")
    def revoke_token_endpoint(token_id: str, request: Request) -> dict[str, Any]:
        if active_store is None:
            raise HTTPException(status_code=404, detail="Tokens API is only enabled in server mode")
        dev_id, actor_role = _current_actor(request)
        existing = next((t for t in active_store.list_tokens() if t["token_id"] == token_id), None)
        if not existing:
            raise HTTPException(status_code=404, detail="Token not found")
        if actor_role != "owner" and existing["developer_id"] != dev_id:
            raise HTTPException(status_code=403, detail="Cannot revoke another developer's token")
        active_store.revoke_token(token_id)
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
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        result = active_store.ingest_events(token, events)
        return {"status": "ok", "repo_id": token.repo_id, "developer_id": token.developer_id, **result}

    @app.get("/api/overview")
    def overview(
        repo: str | None = Query(default=None),
        role: str | None = Query(default=None),
        stage: str | None = Query(default=None),
        cat: str | None = Query(default=None),
        rule: str | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> dict[str, Any]:
        full, snap = _snapshot(repo, role, stage, cat, rule, q)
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
    def repos() -> dict[str, Any]:
        _, snap = _snapshot()
        return {"repos": snap["repos"]}

    @app.get("/api/tasks")
    def tasks(
        repo: str | None = Query(default=None),
        role: str | None = Query(default=None),
        status: str | None = Query(default=None),
        risk: str | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> dict[str, Any]:
        _, snap = _snapshot(repo=repo, role=role, stage=status, q=q)
        rows = snap["tasks"]
        if risk:
            rows = [t for t in rows if t["risk"].lower() == risk.lower()]
        return {"tasks": rows}

    @app.get("/api/events")
    def events(
        repo: str | None = Query(default=None),
        role: str | None = Query(default=None),
        include_hooks: bool = Query(default=False),
        limit: int = Query(default=250, ge=1, le=2000),
    ) -> dict[str, Any]:
        _, snap = _snapshot(repo=repo, role=role)
        rows = snap["events"]
        if not include_hooks:
            rows = [e for e in rows if not is_hook_telemetry(e["event_type"])]
        return {"events": rows[:limit], "total_matching": len(rows)}

    @app.get("/api/scorecard")
    def scorecard(
        repo: str | None = Query(default=None),
        role: str | None = Query(default=None),
        cat: str | None = Query(default=None),
        rule: str | None = Query(default=None),
    ) -> dict[str, Any]:
        _, snap = _snapshot(repo=repo, role=role, cat=cat, rule=rule)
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
        repo: str | None = Query(default=None),
        role: str | None = Query(default=None),
        category: str | None = Query(default=None),
    ) -> dict[str, Any]:
        _, snap = _snapshot(repo=repo, role=role, cat=category)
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
        return FileResponse(STATIC_DIR / "index.html")

    return app
