"""Read-only FastAPI application for AgentKit Console (P2 Local Mode)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from agentkit_console.reader import (
    RepoConfig,
    build_portfolio_snapshot,
    is_hook_telemetry,
    read_coaching_file,
    read_discussion_file,
    read_tech_review_file,
    resolve_repo_configs,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(repo_paths: list[Path]) -> FastAPI:
    repo_configs: list[RepoConfig] = resolve_repo_configs(repo_paths)
    app = FastAPI(
        title="AgentKit Console (P2 Local Mode)",
        description="Read-only local multi-repo control plane for AgentKit ecosystems.",
        version="0.3.0",
    )

    def _snapshot(
        repo: str | None = None,
        role: str | None = None,
        stage: str | None = None,
        cat: str | None = None,
        rule: str | None = None,
        q: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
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
        return {
            "status": "ok",
            "mode": "read-only-local-sqlite",
            "repos": [{"repo_id": r.repo_id, "name": r.product_name, "path": str(r.path)} for r in repo_configs],
        }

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
