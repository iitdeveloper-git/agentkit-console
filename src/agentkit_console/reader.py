"""Read-only multi-repo telemetry, task, mistake, coaching, and chart reader for P2 Local Mode."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TELEMETRY_TYPES = {
    "hook_pretooluse",
    "hook_posttooluse",
    "session_stop",
    "session_start",
    "subagent_stop",
}
TASK_QUEUES = ("backlog", "in-progress", "review", "waiting-review", "waiting-owner", "done")
SYSTEM_ROLES = {"orchestrator", "self-test", "run-loop", "git-hook", "unknown"}
OWNER_ROLES = {"owner"}
GIT_IDENTITY_STRINGS = {"iitdeveloper agent", "org agent", "ravi kant yadav", "unassigned", "unknown", ""}
KNOWN_AGENT_ROLES = {
    "cto",
    "product-manager",
    "manager",
    "architect",
    "builder",
    "reviewer",
    "tester",
    "security",
    "ui-ux-designer",
    "docs-writer",
    "market-analyst",
    "sales-marketing",
    "deployer",
    "verifier",
}
PRODUCT_MAP = {
    "ett_gns": "Sendrin",
    "sendrin": "Sendrin",
    "iam": "IAM",
    "agentkit": "AgentKit",
    "agentkit-console": "AgentKit Console",
}
VALID_MD_NAME = re.compile(r"^[A-Za-z0-9._-]+\.md$")
DEFAULT_ATTRIBUTION_CUTOFF = "2026-12-10T22:14:37"
STATUS_CONFIG = {
    "working_minutes": int(os.environ.get("AGENTKIT_WORKING_MINUTES", "5")),
    "stale_minutes": int(os.environ.get("AGENTKIT_STALE_MINUTES", "15")),
}


@dataclass(frozen=True)
class RepoConfig:
    repo_id: str
    name: str
    product_name: str
    path: Path


def is_hook_telemetry(event_type: str) -> bool:
    return event_type in TELEMETRY_TYPES or event_type.startswith("hook_")


def _read_yaml_scalar(yaml_text: str, key: str) -> str:
    m = re.search(rf"(?m)^\s*{re.escape(key)}\s*:\s*[\"']?([^\"'#\r\n]+?)[\"']?\s*(?:#.*)?$", yaml_text)
    return m.group(1).strip() if m else ""


def _read_project_name(yaml_text: str) -> str:
    m = re.search(r"(?ms)^project\s*:\s*\r?\n((?:[ \t]+.*\r?\n?)*)", yaml_text)
    if not m:
        return ""
    return _read_yaml_scalar(m.group(1), "name")


def _detect_github_repo_slug(repo_path: Path) -> str:
    cfg = repo_path / ".git" / "config"
    if not cfg.is_file():
        return ""
    txt = cfg.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?\s*$", txt, flags=re.MULTILINE)
    return m.group(1) if m else ""


def _format_age(ts_iso: str, now_ts: float) -> tuple[float, str]:
    if not ts_iso:
        return 0.0, "—"
    try:
        dt = datetime.fromisoformat(ts_iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        hrs = max(0.0, (now_ts - dt.timestamp()) / 3600.0)
        if hrs < 1.0:
            return round(hrs, 1), f"{max(1, int(hrs * 60))}m"
        if hrs < 48.0:
            return round(hrs, 1), f"{int(hrs)}h"
        return round(hrs, 1), f"{int(hrs // 24)}d"
    except ValueError:
        return 0.0, "—"


def _infer_setup_level(repo_path: Path, raw_profile: str) -> str:
    p = raw_profile.lower().strip()
    if p in ("minimal", "basic"):
        return "Basic"
    if p == "standard":
        return "Standard"
    if p == "full":
        return "Full"
    has_ci = (repo_path / ".github" / "workflows").is_dir()
    has_agents = (repo_path / "scripts" / "agents" / "guard-check").is_file() or (repo_path / "ecosystem.yaml").is_file()
    if has_ci and has_agents:
        return "Full"
    if has_ci or (repo_path / "tests").is_dir() or (repo_path / "scripts").is_dir():
        return "Standard"
    return "Basic"


def resolve_repo_configs(paths: list[Path]) -> list[RepoConfig]:
    configs: list[RepoConfig] = []
    seen_ids: dict[str, int] = {}
    seen_paths: set[Path] = set()
    for raw in paths:
        resolved = raw.expanduser().resolve()
        if not resolved.exists() or not resolved.is_dir() or resolved in seen_paths:
            continue
        seen_paths.add(resolved)
        eco_path = resolved / "ecosystem.yaml"
        name = resolved.name
        if eco_path.is_file():
            eco_txt = eco_path.read_text(encoding="utf-8", errors="replace")
            project_name = _read_project_name(eco_txt)
            if project_name:
                name = project_name
        product_name = PRODUCT_MAP.get(resolved.name.lower()) or PRODUCT_MAP.get(name.lower()) or name
        base_id = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "repo"
        count = seen_ids.get(base_id, 0) + 1
        seen_ids[base_id] = count
        repo_id = base_id if count == 1 else f"{base_id}-{count}"
        configs.append(RepoConfig(repo_id=repo_id, name=name, product_name=product_name, path=resolved))
    return configs


def open_readonly_sqlite(db_path: Path) -> sqlite3.Connection | None:
    if not db_path.is_file():
        return None
    uri = f"file:{db_path.resolve()}?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=0.5)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    out.append(obj)
            except json.JSONDecodeError:
                continue
    return out


def _normalize_event(raw: dict[str, Any], repo_cfg: RepoConfig) -> dict[str, Any]:
    files_val = raw.get("files")
    if files_val is None and isinstance(raw.get("files_json"), str):
        try:
            files_val = json.loads(raw["files_json"])
        except json.JSONDecodeError:
            files_val = []
    if not isinstance(files_val, list):
        files_val = []
    cost_raw = raw.get("cost_usd")
    cost_usd = None
    if cost_raw is not None and cost_raw != "":
        try:
            cost_usd = float(cost_raw)
        except (TypeError, ValueError):
            cost_usd = None
    try:
        tok = int(raw.get("tokens_estimate") or 0)
    except (TypeError, ValueError):
        tok = 0

    event_type = str(raw.get("event_type") or "")
    agent = str(raw.get("agent") or "unknown") or "unknown"
    summary = str(raw.get("summary") or "")
    model = str(raw.get("model") or "").strip() or "unspecified"

    if event_type == "enforcement_override" and agent in ("", "unknown") and "used by " in summary:
        agent = "owner"

    return {
        "event_id": str(raw.get("event_id") or ""),
        "ts": str(raw.get("ts") or ""),
        "repo_id": repo_cfg.repo_id,
        "repo": repo_cfg.product_name,
        "repo_dir": repo_cfg.name,
        "machine_id": str(raw.get("machine_id") or ""),
        "session_id": str(raw.get("session_id") or ""),
        "parent_session_id": raw.get("parent_session_id"),
        "runtime": str(raw.get("runtime") or ""),
        "model": model,
        "agent": agent,
        "is_system": agent in SYSTEM_ROLES,
        "is_owner": agent in OWNER_ROLES,
        "parent_agent": raw.get("parent_agent"),
        "task_id": str(raw.get("task_id") or "unassigned") or "unassigned",
        "event_type": event_type,
        "tool": str(raw.get("tool") or ""),
        "summary": summary,
        "files": files_val,
        "result": str(raw.get("result") or ""),
        "tokens_estimate": tok,
        "tokens_status": raw.get("tokens_status"),
        "cost_usd": cost_usd,
    }


def _read_events(repo_cfg: RepoConfig) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    db = open_readonly_sqlite(repo_cfg.path / ".agentkit" / "state.db")
    if db is not None:
        try:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "events" in tables:
                cols = [r[1] for r in db.execute("PRAGMA table_info(events)").fetchall()]
                cur = db.execute(f"SELECT {', '.join(cols)} FROM events ORDER BY ts ASC")
                for row in cur.fetchall():
                    ev = _normalize_event(dict(zip(cols, row)), repo_cfg)
                    key = ev["event_id"] or f"{ev['ts']}|{ev['event_type']}|{ev['summary']}"
                    if key not in merged:
                        order.append(key)
                    merged[key] = ev
        except sqlite3.Error:
            pass
        finally:
            db.close()

    for raw in _read_jsonl(repo_cfg.path / "logs" / "events.jsonl"):
        ev = _normalize_event(raw, repo_cfg)
        key = ev["event_id"] or f"{ev['ts']}|{ev['event_type']}|{ev['summary']}"
        if key not in merged:
            order.append(key)
            merged[key] = ev
        else:
            existing = merged[key]
            if not existing.get("tokens_status") and ev.get("tokens_status"):
                existing["tokens_status"] = ev["tokens_status"]
            if existing.get("cost_usd") is None and ev.get("cost_usd") is not None:
                existing["cost_usd"] = ev["cost_usd"]
            if not existing.get("tokens_estimate") and ev.get("tokens_estimate"):
                existing["tokens_estimate"] = ev["tokens_estimate"]

    events = [merged[k] for k in order]
    events.sort(key=lambda e: e["ts"])
    return events


def _normalize_mistake(raw: dict[str, Any], repo_cfg: RepoConfig) -> dict[str, Any]:
    files_val = raw.get("files")
    if files_val is None and isinstance(raw.get("files_json"), str):
        try:
            files_val = json.loads(raw["files_json"])
        except json.JSONDecodeError:
            files_val = []
    if not isinstance(files_val, list):
        files_val = []
    return {
        "mistake_id": str(raw.get("mistake_id") or ""),
        "ts": str(raw.get("ts") or ""),
        "repo_id": repo_cfg.repo_id,
        "repo": repo_cfg.product_name,
        "agent": str(raw.get("agent") or "unknown") or "unknown",
        "model": str(raw.get("model") or "").strip() or "unspecified",
        "runtime": str(raw.get("runtime") or ""),
        "task_id": str(raw.get("task_id") or raw.get("task") or "unassigned") or "unassigned",
        "category": str(raw.get("category") or "unknown"),
        "severity": str(raw.get("severity") or "medium"),
        "files": files_val,
        "caught_by": str(raw.get("caught_by") or ""),
        "description": str(raw.get("description") or ""),
        "check_added": str(raw.get("check_added") or ""),
    }


def _read_mistakes(repo_cfg: RepoConfig) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    db = open_readonly_sqlite(repo_cfg.path / ".agentkit" / "state.db")
    if db is not None:
        try:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "mistakes" in tables:
                cols = [r[1] for r in db.execute("PRAGMA table_info(mistakes)").fetchall()]
                cur = db.execute(f"SELECT {', '.join(cols)} FROM mistakes ORDER BY ts ASC")
                for row in cur.fetchall():
                    m = _normalize_mistake(dict(zip(cols, row)), repo_cfg)
                    key = m["mistake_id"] or f"{m['ts']}|{m['category']}|{m['description'][:60]}"
                    if key not in merged:
                        order.append(key)
                    merged[key] = m
        except sqlite3.Error:
            pass
        finally:
            db.close()

    for raw in _read_jsonl(repo_cfg.path / "logs" / "mistakes.jsonl"):
        m = _normalize_mistake(raw, repo_cfg)
        key = m["mistake_id"] or f"{m['ts']}|{m['category']}|{m['description'][:60]}"
        if key not in merged:
            order.append(key)
            merged[key] = m

    out = [merged[k] for k in order]
    out.sort(key=lambda m: m["ts"])
    return out


def _extract_field(text: str, label: str) -> str:
    m = re.search(rf"(?im)(?:^|\s)-\s*(?:\*\*)?{re.escape(label)}(?:\*\*)?\s*:\s*([^-\r\n][^\r\n]*?)(?=\s+-\s+\w|$)", text)
    if m:
        return m.group(1).strip()
    m2 = re.search(rf"(?im)^\s*(?:-\s*)?(?:\*\*)?{re.escape(label)}(?:\*\*)?\s*:\s*(.+)$", text)
    return m2.group(1).strip() if m2 else ""


def _extract_section(text: str, heading: str) -> str:
    m = re.search(rf"(?ims)^##\s+{re.escape(heading)}[^\r\n]*\r?\n(.*?)(?=^##\s+|\Z)", text)
    if not m:
        return ""
    lines = [ln.strip() for ln in m.group(1).strip().splitlines() if ln.strip()]
    return " ".join(lines)[:280]


def _classify_rule(summary: str) -> str:
    s = summary.lower()
    if "protected branch 'dev'" in s or "protected branch" in s:
        return "protected-branch-push"
    if "push to main" in s or "git push --all" in s:
        return "main-or-bulk-push"
    if "deploy" in s or "prod/uat" in s:
        return "deploy-actor-lock"
    if "coaching" in s:
        return "coaching-write-only"
    if "secret file" in s or ".env" in s:
        return "secret-file-guard"
    if "release/rc tags" in s:
        return "release-tag-guard"
    if "outside assigned task worktree" in s:
        return "worktree-boundary"
    if "scripts/agents/" in s or "guard-check" in s:
        return "enforcement-scripts"
    if ".worktrees/" in s:
        return "worktree-owner-script"
    if ".github/" in s:
        return "ci-workflow-guard"
    if "agents.md" in s or "ecosystem.yaml" in s or "docs/agent-" in s:
        return "governance-config"
    return "other"


def _resolve_task_role(
    raw_owner: str,
    raw_claimed: str,
    tevs: list[dict[str, Any]],
    disc_txt: str,
    queue: str,
) -> str:
    # Check Claimed by / Owner if it's an actual AgentKit role (never git identity like "IITDeveloper Agent")
    for cand in (raw_claimed, raw_owner):
        c_low = cand.strip().lower()
        if c_low and c_low not in GIT_IDENTITY_STRINGS:
            for r in KNOWN_AGENT_ROLES:
                if r in c_low:
                    return r
    # Check non-system events for this task
    if tevs:
        non_sys = [e["agent"] for e in tevs if e["agent"] in KNOWN_AGENT_ROLES]
        if non_sys:
            return non_sys[0]
    # Check discussion text for role markers like `architect` or `builder`
    if disc_txt:
        for role in ("architect", "builder", "security", "tester", "cto", "product-manager", "reviewer"):
            if f"`{role}`" in disc_txt.lower():
                return role
    # Completed/waiting tasks written by git identity "IITDeveloper Agent" were executed by builder
    if raw_owner.strip().lower() == "iitdeveloper agent" or queue in ("done", "waiting-owner", "review", "waiting-review"):
        return "builder"
    return "unclaimed"


def _merged_task_ids_from_git(repo_path: Path) -> set[str]:
    """Return task IDs mentioned in recent commits on integration/default branches."""
    if not (repo_path / ".git").exists():
        return set()
    refs: list[str] = []
    for ref in ("origin/dev", "origin/main", "dev", "main"):
        rc = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "--verify", "--quiet", ref],
            capture_output=True,
            text=True,
            check=False,
        )
        if rc.returncode == 0:
            refs.append(ref)
    if not refs:
        refs = ["HEAD"]
    out = subprocess.run(
        ["git", "-C", str(repo_path), "log", "-n", "150", "--format=%s", *refs],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        return set()
    return set(re.findall(r"\b([A-Z]+-\d+[a-z]?|[A-Z]+-[A-Z]+-\d+|E2E-FIX|CORE-CTO-QC)\b", out.stdout))


def _last_fetch_at(repo_path: Path) -> str | None:
    """Time of the newest non-empty FETCH_HEAD in the repo or its worktrees.

    A failed fetch leaves an empty FETCH_HEAD with a new mtime, so those are skipped.
    """
    # Without this, git walks up and reports an enclosing repo whose merges are never read.
    if not (repo_path / ".git").exists():
        return None
    try:
        rc = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=False,
        )
        if rc.returncode != 0:
            return None
        common = repo_path / rc.stdout.strip()
        stats = [f.stat() for f in (common / "FETCH_HEAD", *common.glob("worktrees/*/FETCH_HEAD")) if f.is_file()]
    except OSError:
        return None
    newest = max((st.st_mtime for st in stats if st.st_size), default=None)
    return None if newest is None else datetime.fromtimestamp(newest, tz=timezone.utc).isoformat()


def _recorded_pr_url(sources: tuple[str, ...], github_slug: str) -> str:
    """First recorded PR, checking each source in order (task file, then discussion).

    Within a source: a link to this repo, then "PR #n", then a link elsewhere.
    """
    for text in sources:
        links = re.findall(r"https://github\.com/[^\s)]+/pull/\d+", text)
        own = [u for u in links if github_slug and f"github.com/{github_slug}/pull/".lower() in u.lower()]
        if own:
            return own[0]
        num = re.search(r"\bPR\s*#(\d+)\b", text)
        if github_slug and num:
            return f"https://github.com/{github_slug}/pull/{num.group(1)}"
        if links:
            return links[0]
    return ""


def _read_tasks(
    repo_cfg: RepoConfig,
    discussions_by_stem: dict[str, Path],
    events: list[dict[str, Any]],
    github_slug: str,
    now_ts: float,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    tasks_root = repo_cfg.path / "tasks"
    tasks: list[dict[str, Any]] = []
    counts = {q: 0 for q in TASK_QUEUES}
    if not tasks_root.is_dir():
        return tasks, counts

    events_by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ev in events:
        if ev["task_id"] and ev["task_id"] != "unassigned":
            events_by_task[ev["task_id"]].append(ev)

    merged_tids = _merged_task_ids_from_git(repo_cfg.path)

    for queue in TASK_QUEUES:
        qdir = tasks_root / queue
        if not qdir.is_dir():
            continue
        for md in sorted(qdir.glob("*.md")):
            if md.name.startswith("_") or md.name == "README.md":
                continue
            effective_status = "done" if (queue != "done" and md.stem in merged_tids) else queue
            counts[effective_status] += 1
            txt = md.read_text(encoding="utf-8", errors="replace")
            title_m = re.search(r"(?m)^#\s+(.+)$", txt)
            title = title_m.group(1).strip() if title_m else md.stem
            expected_outcome = _extract_field(txt, "Expected outcome") or _extract_section(txt, "Expected outcome")
            outcome_result = _extract_field(txt, "Outcome result") or ("unknown" if effective_status == "done" else "pending")
            disc_path = discussions_by_stem.get(md.stem)
            disc_txt = disc_path.read_text(encoding="utf-8", errors="replace") if disc_path else ""

            tevs = events_by_task.get(md.stem, [])
            first_ts = tevs[0]["ts"] if tevs else datetime.fromtimestamp(md.stat().st_mtime, tz=timezone.utc).isoformat()
            age_hours, age_label = _format_age(first_ts, now_ts)

            reviews = [e for e in tevs if e["event_type"] == "review_verdict"]
            approvals = sum(1 for e in reviews if e["result"] == "approved")
            changes_req = sum(1 for e in reviews if e["result"] == "changes_requested")

            has_tok = any(e.get("tokens_status") == "recorded" for e in tevs)
            tok_sum = sum(int(e.get("tokens_estimate") or 0) for e in tevs if e.get("tokens_status") == "recorded") if has_tok else None
            cost_vals = [float(e["cost_usd"]) for e in tevs if e.get("tokens_status") == "recorded" and e.get("cost_usd") is not None]
            cost_sum = round(sum(cost_vals), 4) if cost_vals else None

            pr_url = _recorded_pr_url((txt, disc_txt), github_slug)

            raw_owner = _extract_field(txt, "Owner agent") or _extract_field(txt, "Outcome owner") or _extract_field(txt, "Owner") or ""
            raw_claimed = _extract_field(txt, "Claimed by") or ""
            owner_agent = _resolve_task_role(raw_owner, raw_claimed, tevs, disc_txt, effective_status)

            tasks.append(
                {
                    "task_id": md.stem,
                    "title": title,
                    "repo_id": repo_cfg.repo_id,
                    "repo": repo_cfg.product_name,
                    "github_slug": github_slug,
                    "status": effective_status,
                    "risk": _extract_field(txt, "Risk") or "unknown",
                    "size": _extract_field(txt, "Size") or "",
                    "owner_agent": owner_agent,
                    "claimed_by": raw_claimed or "unclaimed",
                    "sellable_item": _extract_field(txt, "Sellable item") or "",
                    "expected_outcome": expected_outcome,
                    "outcome_result": outcome_result,
                    "age_hours": age_hours,
                    "age_label": age_label,
                    "review_rounds": len(reviews),
                    "approvals": approvals,
                    "changes_requested": changes_req,
                    "tokens_recorded": tok_sum,
                    "cost_usd": cost_sum,
                    "pr_url": pr_url,
                    "has_discussion": disc_path is not None,
                    "discussion_name": disc_path.name if disc_path else "",
                    "body": txt,
                }
            )
    return tasks, counts


def _read_sellable(repo_cfg: RepoConfig) -> tuple[int, int, int | None]:
    sellable_path = repo_cfg.path / "docs" / "product" / "definition-of-sellable.md"
    if not sellable_path.is_file():
        return 0, 0, None
    txt = sellable_path.read_text(encoding="utf-8", errors="replace")
    done = len(re.findall(r"^- \[x\] ", txt, flags=re.MULTILINE | re.IGNORECASE))
    pending = len(re.findall(r"^- \[ \] ", txt, flags=re.MULTILINE))
    total = done + pending
    if total == 0:
        return 0, 0, None
    return done, total, (done * 100 // total)


def _attribution_stats(events: list[dict[str, Any]]) -> dict[str, Any]:
    if not events:
        return {"total": 0, "role_attributed": 0, "role_pct": None, "actions": 0, "action_task_pct": None}
    role_ok = sum(1 for e in events if e["agent"] not in ("", "unknown"))
    actions = [e for e in events if not is_hook_telemetry(e["event_type"])]
    act_task_ok = sum(1 for e in actions if e["task_id"] not in ("", "unassigned"))
    return {
        "total": len(events),
        "role_attributed": role_ok,
        "role_pct": round(role_ok * 100.0 / len(events), 1),
        "actions": len(actions),
        "action_task_pct": round(act_task_ok * 100.0 / len(actions), 1) if actions else None,
    }


def read_repo_snapshot(repo_cfg: RepoConfig, now_ts: float | None = None) -> dict[str, Any]:
    now_val = now_ts or datetime.now(timezone.utc).timestamp()
    eco_path = repo_cfg.path / "ecosystem.yaml"
    eco_txt = eco_path.read_text(encoding="utf-8", errors="replace") if eco_path.is_file() else ""
    raw_profile = _read_yaml_scalar(eco_txt, "profile")
    setup_level = _infer_setup_level(repo_cfg.path, raw_profile)
    cutoff = _read_yaml_scalar(eco_txt, "attribution_fix_ts") or DEFAULT_ATTRIBUTION_CUTOFF
    github_slug = _detect_github_repo_slug(repo_cfg.path)

    disc_dir = repo_cfg.path / "logs" / "discussions"
    disc_files = sorted(p for p in disc_dir.glob("*.md") if not p.name.startswith("_")) if disc_dir.is_dir() else []
    disc_by_stem = {p.stem: p for p in disc_files}

    tech_dir = repo_cfg.path / "logs" / "tech-review"
    tech_files = sorted((p for p in tech_dir.glob("*.md") if not p.name.startswith("_")), reverse=True) if tech_dir.is_dir() else []
    latest_tech_review = tech_files[0] if tech_files else None

    events = _read_events(repo_cfg)
    mistakes = _read_mistakes(repo_cfg)
    tasks, queue_counts = _read_tasks(repo_cfg, disc_by_stem, events, github_slug, now_val)
    sell_done, sell_total, sell_pct = _read_sellable(repo_cfg)

    hook_events = [e for e in events if is_hook_telemetry(e["event_type"])]
    action_events = [e for e in events if not is_hook_telemetry(e["event_type"])]
    guardrail_blocks = [e for e in events if e["event_type"] == "guardrail_blocked"]
    overrides = [e for e in events if e["event_type"] == "enforcement_override"]

    pre_events = [e for e in events if e["ts"] < cutoff]
    post_events = [e for e in events if e["ts"] >= cutoff]
    attr_all = _attribution_stats(events)
    attr_pre = _attribution_stats(pre_events)
    attr_post = _attribution_stats(post_events)
    headline_attr_pct = attr_post["role_pct"] if post_events else attr_all["role_pct"]

    last_fetch_at = _last_fetch_at(repo_cfg.path)

    summary = {
        "last_fetch_at": last_fetch_at,
        "data_age_label": _format_age(last_fetch_at, now_val)[1] if last_fetch_at else None,
        "repo_id": repo_cfg.repo_id,
        "name": repo_cfg.product_name,
        "dir_name": repo_cfg.name,
        "path": str(repo_cfg.path),
        "github_slug": github_slug,
        "setup_level": setup_level,
        "has_state_db": (repo_cfg.path / ".agentkit" / "state.db").is_file(),
        "has_ecosystem_yaml": eco_path.is_file(),
        "total_events": len(events),
        "action_events_count": len(action_events),
        "hook_events_count": len(hook_events),
        "guardrail_blocks_count": len(guardrail_blocks),
        "enforcement_overrides_count": len(overrides),
        "mistakes_count": len(mistakes),
        "discussions_count": len(disc_files),
        "discussions": [p.name for p in disc_files],
        "tech_reviews": [p.name for p in tech_files],
        "latest_tech_review": latest_tech_review.name if latest_tech_review else "",
        "queue_counts": queue_counts,
        "open_tasks_count": sum(queue_counts[k] for k in ("backlog", "in-progress", "review", "waiting-review", "waiting-owner")),
        "sellable_done": sell_done,
        "sellable_total": sell_total,
        "sellable_pct": sell_pct,
        "sellable_status": f"{sell_pct}%" if sell_pct is not None else "not set up",
        "role_attributed_pct": headline_attr_pct,
        "action_task_attributed_pct": attr_post["action_task_pct"] if post_events else attr_all["action_task_pct"],
        "attribution": {"all": attr_all, "pre_fix": attr_pre, "post_fix": attr_post, "cutoff": cutoff},
    }
    return {
        "summary": summary,
        "events": events,
        "mistakes": mistakes,
        "tasks": tasks,
        "guardrail_blocks": guardrail_blocks,
        "overrides": overrides,
    }


def build_portfolio_snapshot(
    repo_configs: list[RepoConfig],
    *,
    role_filter: str = "",
    stage_filter: str = "",
    cat_filter: str = "",
    rule_filter: str = "",
    search_filter: str = "",
    now_ts: float | None = None,
) -> dict[str, Any]:
    now_val = now_ts or datetime.now(timezone.utc).timestamp()
    snapshots = [read_repo_snapshot(cfg, now_ts=now_val) for cfg in repo_configs]
    all_events: list[dict[str, Any]] = []
    all_mistakes: list[dict[str, Any]] = []
    all_tasks: list[dict[str, Any]] = []
    all_blocks: list[dict[str, Any]] = []
    all_overrides: list[dict[str, Any]] = []
    repos_summary: list[dict[str, Any]] = []

    for snap in snapshots:
        repos_summary.append(snap["summary"])
        all_events.extend(snap["events"])
        all_mistakes.extend(snap["mistakes"])
        all_tasks.extend(snap["tasks"])
        all_blocks.extend(snap["guardrail_blocks"])
        all_overrides.extend(snap["overrides"])

    # Apply consistent filters across ALL panels & KPIs when requested
    if role_filter:
        rf = role_filter.lower()
        all_events = [e for e in all_events if e["agent"].lower() == rf]
        all_mistakes = [m for m in all_mistakes if m["agent"].lower() == rf]
        all_tasks = [t for t in all_tasks if t["owner_agent"].lower() == rf]
        all_blocks = [b for b in all_blocks if b["agent"].lower() == rf]
        all_overrides = [o for o in all_overrides if o["agent"].lower() == rf]
    if stage_filter:
        sf = stage_filter.lower()
        all_tasks = [t for t in all_tasks if t["status"].lower() == sf]
    if cat_filter:
        cf = cat_filter.lower()
        all_mistakes = [m for m in all_mistakes if m["category"].lower() == cf]
    if rule_filter:
        ruf = rule_filter.lower()
        all_blocks = [b for b in all_blocks if _classify_rule(b["summary"]) == ruf]
        all_overrides = [o for o in all_overrides if _classify_rule(o["summary"]) == ruf]
    if search_filter:
        sq = search_filter.strip().lower()
        all_tasks = [
            t for t in all_tasks
            if sq in f"{t['task_id']} {t['title']} {t['owner_agent']} {t['repo']}".lower()
        ]

    all_events.sort(key=lambda e: e["ts"], reverse=True)
    all_mistakes.sort(key=lambda m: m["ts"], reverse=True)
    all_blocks.sort(key=lambda e: e["ts"], reverse=True)
    all_overrides.sort(key=lambda e: e["ts"], reverse=True)

    # First-pass approval rate
    task_verdicts: dict[tuple[str, str], list[str]] = defaultdict(list)
    for ev in reversed(all_events):
        if ev["event_type"] == "review_verdict" and ev["task_id"] not in ("", "unassigned"):
            task_verdicts[(ev["repo_id"], ev["task_id"])].append(ev["result"])
    first_pass_ok = sum(1 for vlist in task_verdicts.values() if vlist and vlist[0] == "approved")
    first_pass_pct = round(first_pass_ok * 100.0 / len(task_verdicts), 1) if task_verdicts else None

    # Tasks count per role
    tasks_per_role: dict[str, dict[str, int]] = defaultdict(lambda: {"done": 0, "active": 0, "waiting": 0, "backlog": 0})
    for t in all_tasks:
        owner = t["owner_agent"] or "unclaimed"
        if t["status"] == "done":
            tasks_per_role[owner]["done"] += 1
        elif t["status"] in ("in-progress", "review"):
            tasks_per_role[owner]["active"] += 1
        elif t["status"] in ("waiting-owner", "waiting-review"):
            tasks_per_role[owner]["waiting"] += 1
        else:
            tasks_per_role[owner]["backlog"] += 1

    # ONE card per role (models nested inside each role card!), Owner & System separated cleanly
    role_buckets: dict[str, dict[str, Any]] = {}
    def _role_bucket(role: str) -> dict[str, Any]:
        rk = role or "unknown"
        if rk not in role_buckets:
            role_buckets[rk] = {
                "agent": rk,
                "is_system": rk in SYSTEM_ROLES,
                "is_owner": rk in OWNER_ROLES,
                "events": 0,
                "action_events": 0,
                "approvals": 0,
                "changes_requested": 0,
                "guardrail_blocks": 0,
                "mistakes": 0,
                "high_critical_mistakes": 0,
                "has_token_data": False,
                "tokens_recorded": 0,
                "cost_usd": 0.0,
                "latest_ts": "",
                "latest_task": "",
                "open_sessions": set(),
                "closed_sessions": set(),
                "quota_blocked": False,
                "models": defaultdict(lambda: {"model": "", "events": 0, "mistakes": 0, "tokens": 0, "cost": 0.0, "has_tok": False}),
            }
        return role_buckets[rk]

    for ev in reversed(all_events):
        b = _role_bucket(ev["agent"])
        b["events"] += 1
        mname = ev["model"] or "unspecified"
        mb = b["models"][mname]
        mb["model"] = mname
        mb["events"] += 1
        sid = ev.get("session_id") or ""
        if ev["event_type"] == "session_start" and sid:
            b["open_sessions"].add(sid)
        elif ev["event_type"] in ("session_stop", "subagent_stop") and sid:
            b["open_sessions"].discard(sid)
            b["closed_sessions"].add(sid)
        if ev["event_type"] == "review_queued":
            b["quota_blocked"] = True
        if ev["ts"] > b["latest_ts"]:
            b["latest_ts"] = ev["ts"]
            if ev["task_id"] not in ("", "unassigned"):
                b["latest_task"] = ev["task_id"]
        if not is_hook_telemetry(ev["event_type"]):
            b["action_events"] += 1
        if ev["event_type"] == "review_verdict":
            if ev["result"] == "approved":
                b["approvals"] += 1
            elif ev["result"] == "changes_requested":
                b["changes_requested"] += 1
        if ev["event_type"] == "guardrail_blocked":
            b["guardrail_blocks"] += 1
        if ev.get("tokens_status") == "recorded":
            b["has_token_data"] = True
            mb["has_tok"] = True
            tok = int(ev.get("tokens_estimate") or 0)
            b["tokens_recorded"] += tok
            mb["tokens"] += tok
            if ev.get("cost_usd") is not None:
                c = float(ev["cost_usd"])
                b["cost_usd"] += c
                mb["cost"] += c

    for m in all_mistakes:
        b = _role_bucket(m["agent"])
        b["mistakes"] += 1
        if m["severity"] in ("high", "critical"):
            b["high_critical_mistakes"] += 1
        mname = m["model"] or "unspecified"
        mb = b["models"][mname]
        mb["model"] = mname
        mb["mistakes"] += 1

    scorecard_agents: list[dict[str, Any]] = []
    scorecard_system: list[dict[str, Any]] = []
    owner_summary: dict[str, Any] | None = None
    total_tok_recorded = 0
    total_cost = 0.0
    any_token_data = False

    for row in sorted(role_buckets.values(), key=lambda r: (-r["mistakes"], -r["guardrail_blocks"], -r["events"], r["agent"])):
        has_tok = row.pop("has_token_data")
        if has_tok:
            any_token_data = True
            total_tok_recorded += row["tokens_recorded"]
            total_cost += row["cost_usd"]
            row["cost_usd"] = round(row["cost_usd"], 4)
        else:
            row["tokens_recorded"] = None
            row["cost_usd"] = None

        model_rows = []
        for mv in sorted(row.pop("models").values(), key=lambda x: -x["events"]):
            model_rows.append({
                "model": mv["model"],
                "events": mv["events"],
                "mistakes": mv["mistakes"],
                "tokens_recorded": mv["tokens"] if mv["has_tok"] else None,
                "cost_usd": round(mv["cost"], 4) if mv["has_tok"] else None,
            })
        row["models"] = model_rows

        tcounts = tasks_per_role.get(row["agent"], {})
        row["tasks_done"] = tcounts.get("done", 0)
        row["tasks_total"] = sum(tcounts.values())
        row["pending_count"] = tcounts.get("backlog", 0) + tcounts.get("active", 0) + tcounts.get("waiting", 0)

        # Completed today / this week from task completion / mtime or event timestamps
        role_tasks = [t for t in all_tasks if t["owner_agent"] == row["agent"]]
        done_tasks = [t for t in role_tasks if t["status"] == "done"]
        row["completed_today"] = sum(1 for t in done_tasks if t["age_hours"] <= 24.0)
        row["completed_week"] = sum(1 for t in done_tasks if t["age_hours"] <= 168.0)

        active_tasks = [t for t in role_tasks if t["status"] in ("in-progress", "review", "waiting-review", "waiting-owner")]
        cur_task_obj = active_tasks[0] if active_tasks else None
        row["current_task"] = cur_task_obj["task_id"] if cur_task_obj else (row["latest_task"] or "—")
        row["current_stage"] = cur_task_obj["status"] if cur_task_obj else ("done" if row["tasks_done"] else "—")

        # Section E: Derived live status (never self-reported)
        open_sess = row.pop("open_sessions") - row.pop("closed_sessions")
        quota_blk = row.pop("quota_blocked")
        _, last_act_lbl = _format_age(row["latest_ts"], now_val)
        row["last_activity_label"] = last_act_lbl
        mins_since = 999999.0
        if row["latest_ts"]:
            try:
                dt = datetime.fromisoformat(row["latest_ts"].replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                mins_since = max(0.0, (now_val - dt.timestamp()) / 60.0)
            except ValueError:
                pass

        waiting_tasks = [t for t in role_tasks if t["status"] in ("review", "waiting-review", "waiting-owner")]
        has_stale_session = bool(open_sess and mins_since >= STATUS_CONFIG["stale_minutes"])
        # Precedence: Waiting task > Blocked > Working (open recent session) > Stale > Idle
        if waiting_tasks:
            live_st = "waiting"
        elif row["high_critical_mistakes"] >= 2 or quota_blk:
            live_st = "blocked"
        elif open_sess and mins_since <= STATUS_CONFIG["working_minutes"]:
            live_st = "working"
        elif has_stale_session:
            live_st = "stale"
        elif open_sess:
            live_st = "working"
        else:
            live_st = "idle"
        row["status"] = live_st
        row["has_stale_session"] = has_stale_session
        row["status_duration_label"] = f"{live_st.capitalize()} · {last_act_lbl}"

        # Rule A4: < 5 tasks -> health_pct = None ("—")
        if row["tasks_total"] >= 5:
            row["health_pct"] = max(15, 100 - row["high_critical_mistakes"] * 15 - row["mistakes"] * 5)
        else:
            row["health_pct"] = None
        rev_tot = row["approvals"] + row["changes_requested"]
        row["first_pass_pct"] = round(row["approvals"] * 100.0 / rev_tot, 1) if rev_tot else None

        if row["is_owner"]:
            owner_summary = row
        elif row["is_system"]:
            scorecard_system.append(row)
        else:
            scorecard_agents.append(row)

    # Rule B10: Group related CTO ACTION & CIRCUIT BREAKER alerts into ONE card per issue
    cat_counts = Counter(m["category"] for m in all_mistakes)
    cat_agents: dict[str, set[str]] = defaultdict(set)
    for m in all_mistakes:
        cat_agents[m["category"]].add(m["agent"])

    alerts = []
    for cat, cnt in cat_counts.most_common():
        if cnt >= 2:
            ag_list = sorted(cat_agents[cat])
            alerts.append({
                "kind": "issue_group",
                "category": cat,
                "agents": ag_list,
                "count": cnt,
                "message": f"{cat} repeated {cnt}x ({', '.join(ag_list)}) -> circuit breaker & automated check",
            })

    attention: list[dict[str, Any]] = []
    summary_by_repo = {r["repo_id"]: r for r in repos_summary}
    for t in all_tasks:
        if t["status"] in ("waiting-owner", "waiting-review"):
            attention.append({
                "kind": t["status"],
                "severity": "high" if t["risk"].lower() == "high" else "warn",
                "title": f"{t['task_id']} ({t['repo']})",
                "detail": f"{'Needs your decision' if t['status'] == 'waiting-owner' else 'Waiting review'} · {t['age_label']} · {t['title']}",
                "task_id": t["task_id"],
                "repo_id": t["repo_id"],
                "pr_url": t["pr_url"],
                "last_fetch_at": summary_by_repo[t["repo_id"]]["last_fetch_at"],
                "data_age_label": summary_by_repo[t["repo_id"]]["data_age_label"],
            })
    for al in alerts:
        attention.append({
            "kind": "issue_group",
            "severity": "bad",
            "title": f"Issue: {al['category']} ({al['count']}x)",
            "detail": al["message"],
            "category": al["category"],
            "agent": al["agents"][0] if len(al["agents"]) == 1 else "",
        })
    for r in scorecard_agents:
        if r.get("has_stale_session"):
            attention.append({
                "kind": "stale_agent",
                "severity": "warn",
                "title": f"Stale session: {r['agent']}",
                "detail": f"Old session open with no activity for {r['last_activity_label']}",
                "agent": r["agent"],
            })

    status_counts = Counter(r["status"] for r in scorecard_agents)
    stale_sessions_count = sum(1 for r in scorecard_agents if r.get("has_stale_session"))

    for ev in all_events:
        if ev["event_type"] == "tech_review":
            attention.append({
                "kind": "cto_review",
                "severity": "info",
                "title": f"CTO Review · {ev['task_id']}",
                "detail": ev["summary"],
                "repo_id": ev["repo_id"],
                "agent": "cto",
                "ts": ev["ts"],
            })
            break

    cutoff = DEFAULT_ATTRIBUTION_CUTOFF
    pre_evs = [e for e in all_events if e["ts"] < cutoff]
    post_evs = [e for e in all_events if e["ts"] >= cutoff]

    # Split unknown events into legacy (before fix) vs post-fix for System & Runtime
    pre_unknown = sum(1 for e in pre_evs if e["agent"] in ("", "unknown"))
    post_unknown = sum(1 for e in post_evs if e["agent"] in ("", "unknown"))
    system_meta = {
        "legacy_unattributed": pre_unknown,
        "post_fix_unattributed": post_unknown,
        "stale_sessions": stale_sessions_count,
    }
    attr_all = _attribution_stats(all_events)
    attr_pre = _attribution_stats(pre_evs)
    attr_post = _attribution_stats(post_evs)

    time_buckets: dict[str, dict[str, int]] = {}
    for ev in reversed(all_events):
        ts = ev["ts"]
        bkey = f"{ts[5:10]} {ts[11:13]}:00" if len(ts) >= 13 else (ts[:10] or "unknown")
        bucket = time_buckets.setdefault(bkey, {"actions": 0, "hooks": 0, "blocks": 0, "mistakes": 0, "role_ok": 0, "total": 0})
        bucket["total"] += 1
        if ev["agent"] not in ("", "unknown"):
            bucket["role_ok"] += 1
        if ev["event_type"] == "guardrail_blocked":
            bucket["blocks"] += 1
        elif is_hook_telemetry(ev["event_type"]):
            bucket["hooks"] += 1
        else:
            bucket["actions"] += 1
    for m in all_mistakes:
        ts = m["ts"]
        bkey = f"{ts[5:10]} {ts[11:13]}:00" if len(ts) >= 13 else (ts[:10] or "unknown")
        bucket = time_buckets.setdefault(bkey, {"actions": 0, "hooks": 0, "blocks": 0, "mistakes": 0, "role_ok": 0, "total": 0})
        bucket["mistakes"] += 1

    timeline = []
    attribution_trend = []
    for k, v in sorted(time_buckets.items()):
        timeline.append({"bucket": k, "actions": v["actions"], "hooks": v["hooks"], "blocks": v["blocks"], "mistakes": v["mistakes"]})
        attribution_trend.append({"bucket": k, "role_pct": round(v["role_ok"] * 100.0 / v["total"], 1) if v["total"] else 100.0, "total": v["total"]})
    timeline = timeline[-18:]
    attribution_trend = attribution_trend[-18:]

    rule_blocks = Counter(_classify_rule(e["summary"]) for e in all_blocks)
    rule_overrides = Counter(_classify_rule(e["summary"]) for e in all_overrides)
    all_rules = sorted(set(rule_blocks) | set(rule_overrides), key=lambda r: -(rule_blocks[r] + rule_overrides[r]))
    blocks_vs_overrides = [{"rule": r, "blocks": rule_blocks[r], "overrides": rule_overrides[r]} for r in all_rules]

    cat_hc = Counter(m["category"] for m in all_mistakes if m["severity"] in ("high", "critical"))
    mistake_categories = [
        {"category": cat, "count": cnt, "high_critical": cat_hc.get(cat, 0)}
        for cat, cnt in cat_counts.most_common()
    ]

    pipeline_stages = [
        {"stage": q, "count": sum(1 for t in all_tasks if t["status"] == q)}
        for q in TASK_QUEUES
    ]
    tasks_per_agent = [
        {"agent": ag, **counts}
        for ag, counts in sorted(tasks_per_role.items(), key=lambda kv: -sum(kv[1].values()))
    ]
    cost_per_task = [
        {"task_id": t["task_id"], "repo": t["repo"], "tokens": t["tokens_recorded"], "cost_usd": t["cost_usd"]}
        for t in all_tasks
        if t["tokens_recorded"] is not None
    ]

    q_counts = Counter(t["status"] for t in all_tasks)
    return {
        "mode": "read-only-local-sqlite",
        "overview": {
            "repos_count": len(repos_summary),
            "total_events": len(all_events),
            "action_events": attr_all["actions"],
            "hook_events": len(all_events) - attr_all["actions"],
            "open_tasks": sum(q_counts[k] for k in ("backlog", "in-progress", "review", "waiting-review", "waiting-owner")),
            "waiting_owner_tasks": q_counts["waiting-owner"],
            "waiting_review_tasks": q_counts["waiting-review"],
            "done_tasks": q_counts["done"],
            "first_pass_pct": first_pass_pct,
            "guardrail_blocks": len(all_blocks),
            "enforcement_overrides": len(all_overrides),
            "mistakes": len(all_mistakes),
            "has_token_data": any_token_data,
            "tokens_recorded": total_tok_recorded if any_token_data else None,
            "cost_usd": round(total_cost, 4) if any_token_data else None,
            "role_attributed_pct": attr_post["role_pct"] if post_evs else attr_all["role_pct"],
            "action_task_attributed_pct": attr_post["action_task_pct"] if post_evs else attr_all["action_task_pct"],
            "attribution": {"all": attr_all, "pre_fix": attr_pre, "post_fix": attr_post, "cutoff": cutoff},
        },
        "repos": repos_summary,
        "attention": attention,
        "tasks": all_tasks,
        "events": all_events,
        "mistakes": all_mistakes,
        "guardrail_blocks": all_blocks,
        "enforcement_overrides": all_overrides,
        "scorecard": scorecard_agents,
        "system_scorecard": scorecard_system,
        "system_meta": system_meta,
        "agent_status_counts": {k: status_counts.get(k, 0) for k in ("working", "waiting", "blocked", "idle", "stale")},
        "owner_activity": owner_summary,
        "alerts": alerts,
        "charts": {
            "timeline": timeline,
            "attribution_trend": attribution_trend,
            "mistake_categories": mistake_categories,
            "blocks_vs_overrides": blocks_vs_overrides,
            "tasks_per_agent": tasks_per_agent,
            "cost_per_task": cost_per_task,
            "pipeline_stages": pipeline_stages,
        },
    }


def _read_safe_repo_doc(repo_configs: list[RepoConfig], repo_id: str, subdir: str, filename: str) -> str | None:
    if not VALID_MD_NAME.match(filename):
        raise ValueError("Invalid filename")
    target_repo = next((r for r in repo_configs if r.repo_id == repo_id or r.name == repo_id), None)
    if target_repo is None:
        return None
    base_dir = (target_repo.path / subdir).resolve()
    candidate = (base_dir / filename).resolve()
    if not candidate.is_relative_to(base_dir) or not candidate.is_file():
        return None
    return candidate.read_text(encoding="utf-8", errors="replace")


def read_discussion_file(repo_configs: list[RepoConfig], repo_id: str, filename: str) -> str | None:
    return _read_safe_repo_doc(repo_configs, repo_id, "logs/discussions", filename)


def read_coaching_file(repo_configs: list[RepoConfig], repo_id: str, role: str) -> str | None:
    clean_role = re.sub(r"[^a-zA-Z0-9_-]", "", role)
    if not clean_role:
        return None
    return _read_safe_repo_doc(repo_configs, repo_id, "docs/agent-ecosystem/coaching", f"{clean_role}.md")


def read_tech_review_file(repo_configs: list[RepoConfig], repo_id: str, filename: str) -> str | None:
    return _read_safe_repo_doc(repo_configs, repo_id, "logs/tech-review", filename)
