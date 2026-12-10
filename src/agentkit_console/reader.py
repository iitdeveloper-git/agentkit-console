"""Read-only multi-repo telemetry, task, mistake, and discussion reader for P2 Local Mode."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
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
VALID_DISCUSSION_NAME = re.compile(r"^[A-Za-z0-9._-]+\.md$")


@dataclass(frozen=True)
class RepoConfig:
    repo_id: str
    name: str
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
        base_id = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "repo"
        count = seen_ids.get(base_id, 0) + 1
        seen_ids[base_id] = count
        repo_id = base_id if count == 1 else f"{base_id}-{count}"
        configs.append(RepoConfig(repo_id=repo_id, name=name, path=resolved))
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
    return {
        "event_id": str(raw.get("event_id") or ""),
        "ts": str(raw.get("ts") or ""),
        "repo_id": repo_cfg.repo_id,
        "repo": repo_cfg.name,
        "machine_id": str(raw.get("machine_id") or ""),
        "session_id": str(raw.get("session_id") or ""),
        "parent_session_id": raw.get("parent_session_id"),
        "runtime": str(raw.get("runtime") or ""),
        "model": str(raw.get("model") or ""),
        "agent": str(raw.get("agent") or "unknown") or "unknown",
        "parent_agent": raw.get("parent_agent"),
        "task_id": str(raw.get("task_id") or "unassigned") or "unassigned",
        "event_type": str(raw.get("event_type") or ""),
        "tool": str(raw.get("tool") or ""),
        "summary": str(raw.get("summary") or ""),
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
            tables = {
                r[0]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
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
        "repo": str(raw.get("repo") or repo_cfg.name),
        "agent": str(raw.get("agent") or "unknown") or "unknown",
        "model": str(raw.get("model") or "unknown") or "unknown",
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
            tables = {
                r[0]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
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


def _read_tasks(repo_cfg: RepoConfig, discussions_by_stem: dict[str, Path]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    tasks_root = repo_cfg.path / "tasks"
    tasks: list[dict[str, Any]] = []
    counts = {q: 0 for q in TASK_QUEUES}
    if not tasks_root.is_dir():
        return tasks, counts

    for queue in TASK_QUEUES:
        qdir = tasks_root / queue
        if not qdir.is_dir():
            continue
        for md in sorted(qdir.glob("*.md")):
            if md.name.startswith("_") or md.name == "README.md":
                continue
            counts[queue] += 1
            txt = md.read_text(encoding="utf-8", errors="replace")
            title_m = re.search(r"(?m)^#\s+(.+)$", txt)
            title = title_m.group(1).strip() if title_m else md.stem
            expected_outcome = _extract_field(txt, "Expected outcome") or _extract_section(txt, "Expected outcome")
            outcome_result = _extract_field(txt, "Outcome result") or ("unknown" if queue == "done" else "pending")
            disc_path = discussions_by_stem.get(md.stem)
            tasks.append(
                {
                    "task_id": md.stem,
                    "title": title,
                    "repo_id": repo_cfg.repo_id,
                    "repo": repo_cfg.name,
                    "status": queue,
                    "risk": _extract_field(txt, "Risk") or "unknown",
                    "size": _extract_field(txt, "Size") or "",
                    "owner_agent": _extract_field(txt, "Owner agent") or _extract_field(txt, "Outcome owner") or _extract_field(txt, "Owner") or "",
                    "claimed_by": _extract_field(txt, "Claimed by") or "unclaimed",
                    "sellable_item": _extract_field(txt, "Sellable item") or "",
                    "expected_outcome": expected_outcome,
                    "outcome_result": outcome_result,
                    "has_discussion": disc_path is not None,
                    "discussion_name": disc_path.name if disc_path else "",
                    "body": txt,
                }
            )
    return tasks, counts


def _read_sellable(repo_cfg: RepoConfig) -> tuple[int, int, int]:
    sellable_path = repo_cfg.path / "docs" / "product" / "definition-of-sellable.md"
    if not sellable_path.is_file():
        return 0, 0, 0
    txt = sellable_path.read_text(encoding="utf-8", errors="replace")
    done = len(re.findall(r"^- \[x\] ", txt, flags=re.MULTILINE | re.IGNORECASE))
    pending = len(re.findall(r"^- \[ \] ", txt, flags=re.MULTILINE))
    total = done + pending
    pct = (done * 100 // total) if total else 0
    return done, total, pct


def read_repo_snapshot(repo_cfg: RepoConfig) -> dict[str, Any]:
    eco_path = repo_cfg.path / "ecosystem.yaml"
    eco_txt = eco_path.read_text(encoding="utf-8", errors="replace") if eco_path.is_file() else ""
    profile = _read_yaml_scalar(eco_txt, "profile") or "none"

    disc_dir = repo_cfg.path / "logs" / "discussions"
    disc_files = (
        sorted(p for p in disc_dir.glob("*.md") if not p.name.startswith("_"))
        if disc_dir.is_dir()
        else []
    )
    disc_by_stem = {p.stem: p for p in disc_files}

    events = _read_events(repo_cfg)
    mistakes = _read_mistakes(repo_cfg)
    tasks, queue_counts = _read_tasks(repo_cfg, disc_by_stem)
    sell_done, sell_total, sell_pct = _read_sellable(repo_cfg)

    hook_events = [e for e in events if is_hook_telemetry(e["event_type"])]
    action_events = [e for e in events if not is_hook_telemetry(e["event_type"])]
    role_attr = sum(1 for e in events if e["agent"] not in ("", "unknown"))
    action_task_attr = sum(1 for e in action_events if e["task_id"] not in ("", "unassigned"))
    hook_in_task = sum(1 for e in hook_events if e["task_id"] not in ("", "unassigned"))

    guardrail_blocks = [e for e in events if e["event_type"] == "guardrail_blocked"]
    overrides = [e for e in events if e["event_type"] == "enforcement_override"]

    summary = {
        "repo_id": repo_cfg.repo_id,
        "name": repo_cfg.name,
        "path": str(repo_cfg.path),
        "profile": profile,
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
        "queue_counts": queue_counts,
        "open_tasks_count": sum(queue_counts[k] for k in ("backlog", "in-progress", "review", "waiting-review", "waiting-owner")),
        "sellable_done": sell_done,
        "sellable_total": sell_total,
        "sellable_pct": sell_pct,
        "role_attributed_pct": round((role_attr * 100.0 / len(events)), 1) if events else 100.0,
        "action_task_attributed_pct": round((action_task_attr * 100.0 / len(action_events)), 1) if action_events else 100.0,
        "hook_in_task_pct": round((hook_in_task * 100.0 / len(hook_events)), 1) if hook_events else 0.0,
    }
    return {
        "summary": summary,
        "events": events,
        "mistakes": mistakes,
        "tasks": tasks,
        "guardrail_blocks": guardrail_blocks,
        "overrides": overrides,
    }


def build_portfolio_snapshot(repo_configs: list[RepoConfig]) -> dict[str, Any]:
    snapshots = [read_repo_snapshot(cfg) for cfg in repo_configs]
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

    all_events.sort(key=lambda e: e["ts"], reverse=True)
    all_mistakes.sort(key=lambda m: m["ts"], reverse=True)
    all_blocks.sort(key=lambda e: e["ts"], reverse=True)
    all_overrides.sort(key=lambda e: e["ts"], reverse=True)

    # CTO Role x Model Scorecard
    score_buckets: dict[tuple[str, str], dict[str, Any]] = {}
    def _bucket(role: str, model: str) -> dict[str, Any]:
        key = (role or "unknown", model or "unknown")
        if key not in score_buckets:
            score_buckets[key] = {
                "agent": key[0],
                "model": key[1],
                "events": 0,
                "action_events": 0,
                "approvals": 0,
                "changes_requested": 0,
                "guardrail_blocks": 0,
                "mistakes": 0,
                "high_critical_mistakes": 0,
                "tokens_recorded": 0,
                "cost_usd": 0.0,
            }
        return score_buckets[key]

    for ev in all_events:
        b = _bucket(ev["agent"], ev["model"])
        b["events"] += 1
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
            b["tokens_recorded"] += int(ev.get("tokens_estimate") or 0)
            if ev.get("cost_usd") is not None:
                b["cost_usd"] += float(ev["cost_usd"])

    for m in all_mistakes:
        b = _bucket(m["agent"], m["model"])
        b["mistakes"] += 1
        if m["severity"] in ("high", "critical"):
            b["high_critical_mistakes"] += 1

    scorecard = sorted(
        score_buckets.values(),
        key=lambda r: (-r["mistakes"], -r["guardrail_blocks"], -r["events"], r["agent"]),
    )
    for row in scorecard:
        row["cost_usd"] = round(row["cost_usd"], 4)

    cat_counts = Counter(m["category"] for m in all_mistakes)
    agent_cat_counts = Counter((m["agent"], m["category"]) for m in all_mistakes)
    alerts = []
    for cat, cnt in cat_counts.most_common():
        if cnt >= 2:
            alerts.append({"kind": "category_repeat", "label": cat, "count": cnt, "message": f"CTO ACTION: '{cat}' repeated {cnt}x"})
    for (ag, cat), cnt in agent_cat_counts.most_common():
        if cnt >= 2:
            alerts.append({"kind": "circuit_breaker", "label": f"{ag}:{cat}", "count": cnt, "message": f"CIRCUIT BREAKER: '{ag}' hit '{cat}' {cnt}x"})

    hook_events = [e for e in all_events if is_hook_telemetry(e["event_type"])]
    action_events = [e for e in all_events if not is_hook_telemetry(e["event_type"])]
    total_role_attr = sum(1 for e in all_events if e["agent"] not in ("", "unknown"))
    total_action_task_attr = sum(1 for e in action_events if e["task_id"] not in ("", "unassigned"))

    # Aggregations for interactive graphs & org/pipeline flows
    time_buckets: dict[str, dict[str, int]] = {}
    for ev in reversed(all_events):
        ts = ev["ts"]
        bkey = f"{ts[5:10]} {ts[11:13]}:00" if len(ts) >= 13 else (ts[:10] or "unknown")
        bucket = time_buckets.setdefault(bkey, {"actions": 0, "hooks": 0, "blocks": 0, "mistakes": 0})
        if ev["event_type"] == "guardrail_blocked":
            bucket["blocks"] += 1
        elif is_hook_telemetry(ev["event_type"]):
            bucket["hooks"] += 1
        else:
            bucket["actions"] += 1
    for m in all_mistakes:
        ts = m["ts"]
        bkey = f"{ts[5:10]} {ts[11:13]}:00" if len(ts) >= 13 else (ts[:10] or "unknown")
        bucket = time_buckets.setdefault(bkey, {"actions": 0, "hooks": 0, "blocks": 0, "mistakes": 0})
        bucket["mistakes"] += 1
    timeline = [{"bucket": k, **v} for k, v in sorted(time_buckets.items())][-18:]

    cat_hc = Counter(m["category"] for m in all_mistakes if m["severity"] in ("high", "critical"))
    mistake_categories = [
        {"category": cat, "count": cnt, "high_critical": cat_hc.get(cat, 0)}
        for cat, cnt in cat_counts.most_common()
    ]

    role_map: dict[str, dict[str, int]] = defaultdict(lambda: {"events": 0, "actions": 0, "blocks": 0, "mistakes": 0})
    for ev in all_events:
        role_key = ev["agent"] or "unknown"
        role_map[role_key]["events"] += 1
        if not is_hook_telemetry(ev["event_type"]):
            role_map[role_key]["actions"] += 1
        if ev["event_type"] == "guardrail_blocked":
            role_map[role_key]["blocks"] += 1
    for m in all_mistakes:
        role_map[m["agent"] or "unknown"]["mistakes"] += 1
    role_nodes = [{"role": r, **vals} for r, vals in sorted(role_map.items(), key=lambda kv: -kv[1]["events"])]

    pipeline_stages = [
        {"stage": q, "count": sum(r["queue_counts"][q] for r in repos_summary)}
        for q in TASK_QUEUES
    ]

    return {
        "mode": "read-only-local-sqlite",
        "overview": {
            "repos_count": len(repos_summary),
            "total_events": len(all_events),
            "action_events": len(action_events),
            "hook_events": len(hook_events),
            "open_tasks": sum(r["open_tasks_count"] for r in repos_summary),
            "waiting_owner_tasks": sum(r["queue_counts"]["waiting-owner"] for r in repos_summary),
            "waiting_review_tasks": sum(r["queue_counts"]["waiting-review"] for r in repos_summary),
            "done_tasks": sum(r["queue_counts"]["done"] for r in repos_summary),
            "guardrail_blocks": len(all_blocks),
            "enforcement_overrides": len(all_overrides),
            "mistakes": len(all_mistakes),
            "role_attributed_pct": round((total_role_attr * 100.0 / len(all_events)), 1) if all_events else 100.0,
            "action_task_attributed_pct": round((total_action_task_attr * 100.0 / len(action_events)), 1) if action_events else 100.0,
        },
        "repos": repos_summary,
        "tasks": all_tasks,
        "events": all_events,
        "mistakes": all_mistakes,
        "guardrail_blocks": all_blocks,
        "enforcement_overrides": all_overrides,
        "scorecard": scorecard,
        "alerts": alerts,
        "charts": {
            "timeline": timeline,
            "mistake_categories": mistake_categories,
            "role_nodes": role_nodes,
            "pipeline_stages": pipeline_stages,
        },
    }


def read_discussion_file(repo_configs: list[RepoConfig], repo_id: str, filename: str) -> str | None:
    if not VALID_DISCUSSION_NAME.match(filename):
        raise ValueError("Invalid discussion filename")
    target_repo = next((r for r in repo_configs if r.repo_id == repo_id or r.name == repo_id), None)
    if target_repo is None:
        return None
    disc_dir = (target_repo.path / "logs" / "discussions").resolve()
    candidate = (disc_dir / filename).resolve()
    if not candidate.is_relative_to(disc_dir) or not candidate.is_file():
        return None
    return candidate.read_text(encoding="utf-8", errors="replace")
