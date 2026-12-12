"""Server-mode persistence store (PostgreSQL via psycopg, or SQLite for tests)."""

from __future__ import annotations

import hashlib
import json
import math
import secrets
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from agentkit_console.reader import is_hook_telemetry

ALLOWED_INGEST_FIELDS = (
    "schema_version",
    "event_id",
    "ts",
    "repo",
    "machine_id",
    "session_id",
    "parent_session_id",
    "runtime",
    "model",
    "agent",
    "parent_agent",
    "task_id",
    "event_type",
    "tool",
    "summary",
    "files",
    "result",
    "tokens_estimate",
    "tokens_status",
    "cost_usd",
)

SYSTEM_AGENTS = {"orchestrator", "git-hook", "run-loop", "self-test", "system"}

SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS projects (
        repo_id TEXT PRIMARY KEY,
        display_name TEXT NOT NULL,
        product_name TEXT NOT NULL,
        profile TEXT NOT NULL DEFAULT 'standard',
        owner TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ingest_tokens (
        token_id TEXT PRIMARY KEY,
        token_hash TEXT UNIQUE NOT NULL,
        repo_id TEXT NOT NULL,
        developer_id TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'developer',
        scope TEXT NOT NULL DEFAULT 'ingest',
        created_at TEXT NOT NULL,
        revoked_at TEXT,
        last_used_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS events (
        event_id TEXT PRIMARY KEY,
        schema_version TEXT NOT NULL,
        ts TEXT NOT NULL,
        repo_id TEXT NOT NULL,
        machine_id TEXT NOT NULL,
        developer_id TEXT NOT NULL,
        session_id TEXT,
        parent_session_id TEXT,
        runtime TEXT,
        model TEXT,
        agent TEXT NOT NULL,
        parent_agent TEXT,
        task_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        tool TEXT,
        summary TEXT,
        files_json TEXT,
        result TEXT,
        tokens_estimate INTEGER DEFAULT 0,
        tokens_status TEXT,
        cost_usd DOUBLE PRECISION,
        received_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS alert_log (
        alert_key TEXT PRIMARY KEY,
        channel TEXT NOT NULL,
        severity TEXT NOT NULL,
        title TEXT NOT NULL,
        detail TEXT NOT NULL,
        sent_at TEXT NOT NULL,
        fallback_used INTEGER NOT NULL DEFAULT 0
    )
    """,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TokenRecord:
    token_id: str
    repo_id: str
    developer_id: str
    role: str
    scope: str
    revoked_at: str | None


class ConsoleStore:
    """Dual-backend store: PostgreSQL (`postgresql://`) or SQLite (`sqlite://`)."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.is_postgres = database_url.startswith(("postgres://", "postgresql://"))
        self._sqlite_conn: sqlite3.Connection | None = None
        if not self.is_postgres:
            path = database_url.removeprefix("sqlite:///") if database_url.startswith("sqlite:///") else ":memory:"
            self._sqlite_conn = sqlite3.connect(path, check_same_thread=False)
            self._sqlite_conn.row_factory = sqlite3.Row
        self.init_schema()

    def _ph(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.is_postgres else sql

    def _connect_pg(self):
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self.database_url, row_factory=dict_row, autocommit=True)

    def _exec(self, sql: str, params: tuple[Any, ...] = (), *, fetch: str = "none") -> Any:
        q = self._ph(sql)
        if self.is_postgres:
            with self._connect_pg() as conn, conn.cursor() as cur:
                cur.execute(q, params)
                if fetch == "one":
                    return cur.fetchone()
                if fetch == "all":
                    return cur.fetchall()
                return cur.rowcount
        assert self._sqlite_conn is not None
        cur = self._sqlite_conn.execute(q, params)
        self._sqlite_conn.commit()
        if fetch == "one":
            row = cur.fetchone()
            return dict(row) if row is not None else None
        if fetch == "all":
            return [dict(r) for r in cur.fetchall()]
        return cur.rowcount

    def init_schema(self) -> None:
        for stmt in SCHEMA_STATEMENTS:
            self._exec(stmt)

    def close(self) -> None:
        if self._sqlite_conn is not None:
            self._sqlite_conn.close()
            self._sqlite_conn = None

    # ---- Projects ----

    def upsert_project(
        self,
        repo_id: str,
        display_name: str,
        product_name: str = "",
        profile: str = "standard",
        owner: str = "",
    ) -> dict[str, Any]:
        now = _now_iso()
        prod = product_name or display_name
        existing = self._exec("SELECT repo_id FROM projects WHERE repo_id = ?", (repo_id,), fetch="one")
        if existing:
            self._exec(
                "UPDATE projects SET display_name = ?, product_name = ?, profile = ?, owner = ? WHERE repo_id = ?",
                (display_name, prod, profile, owner, repo_id),
            )
        else:
            self._exec(
                "INSERT INTO projects (repo_id, display_name, product_name, profile, owner, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (repo_id, display_name, prod, profile, owner, now),
            )
        return {"repo_id": repo_id, "display_name": display_name, "product_name": prod, "profile": profile, "owner": owner}

    def list_projects(self) -> list[dict[str, Any]]:
        return self._exec("SELECT * FROM projects ORDER BY repo_id ASC", fetch="all")

    # ---- Scoped write-only ingest tokens ----

    def create_token(
        self,
        repo_id: str,
        developer_id: str,
        role: str = "developer",
        scope: str = "ingest",
    ) -> tuple[str, dict[str, Any]]:
        token_id = f"tok_{secrets.token_hex(6)}"
        raw_token = f"akc_{secrets.token_urlsafe(32)}"
        now = _now_iso()
        self.upsert_project(repo_id, repo_id)
        self._exec(
            """
            INSERT INTO ingest_tokens (token_id, token_hash, repo_id, developer_id, role, scope, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (token_id, hash_token(raw_token), repo_id, developer_id, role, scope, now),
        )
        return raw_token, {
            "token_id": token_id,
            "repo_id": repo_id,
            "developer_id": developer_id,
            "role": role,
            "scope": scope,
            "created_at": now,
        }

    def authenticate_ingest_token(self, raw_token: str) -> TokenRecord | None:
        if not raw_token:
            return None
        row = self._exec(
            "SELECT token_id, repo_id, developer_id, role, scope, revoked_at FROM ingest_tokens WHERE token_hash = ?",
            (hash_token(raw_token),),
            fetch="one",
        )
        if not row or row["revoked_at"] is not None or row["scope"] != "ingest":
            return None
        self._exec("UPDATE ingest_tokens SET last_used_at = ? WHERE token_id = ?", (_now_iso(), row["token_id"]))
        return TokenRecord(
            token_id=row["token_id"],
            repo_id=row["repo_id"],
            developer_id=row["developer_id"],
            role=row["role"],
            scope=row["scope"],
            revoked_at=row["revoked_at"],
        )

    def revoke_token(self, token_id: str) -> bool:
        count = self._exec(
            "UPDATE ingest_tokens SET revoked_at = ? WHERE token_id = ? AND revoked_at IS NULL",
            (_now_iso(), token_id),
        )
        return bool(count)

    def rotate_token(self, token_id: str) -> tuple[str, dict[str, Any]] | None:
        row = self._exec(
            "SELECT token_id, repo_id, developer_id, role, scope FROM ingest_tokens WHERE token_id = ?",
            (token_id,),
            fetch="one",
        )
        if not row:
            return None
        self.revoke_token(token_id)
        return self.create_token(row["repo_id"], row["developer_id"], role=row["role"], scope=row["scope"])

    def list_tokens(self) -> list[dict[str, Any]]:
        return self._exec(
            "SELECT token_id, repo_id, developer_id, role, scope, created_at, revoked_at, last_used_at FROM ingest_tokens ORDER BY created_at DESC",
            fetch="all",
        )

    # ---- Event ingest ----

    def ingest_events(self, token: TokenRecord, events: list[dict[str, Any]]) -> dict[str, int]:
        now = _now_iso()
        inserted = 0
        duplicates = 0
        for raw in events:
            clean = {k: raw.get(k) for k in ALLOWED_INGEST_FIELDS}
            event_id = str(clean.get("event_id") or "").strip()
            ts = str(clean.get("ts") or now)
            cost_raw = clean.get("cost_usd")
            cost_val = (
                float(cost_raw)
                if isinstance(cost_raw, (int, float))
                and not isinstance(cost_raw, bool)
                and math.isfinite(float(cost_raw))
                and float(cost_raw) >= 0.0
                else None
            )
            tokens_est = int(clean.get("tokens_estimate") or 0)
            files_json = json.dumps(clean.get("files") if isinstance(clean.get("files"), list) else [])
            # Server-side identity: always derive developer_id and repo_id from the token.
            sql = (
                """
                INSERT INTO events (
                    event_id, schema_version, ts, repo_id, machine_id, developer_id,
                    session_id, parent_session_id, runtime, model, agent, parent_agent,
                    task_id, event_type, tool, summary, files_json, result,
                    tokens_estimate, tokens_status, cost_usd, received_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (event_id) DO NOTHING
                """
            )
            params = (
                event_id,
                str(clean.get("schema_version") or "1.0"),
                ts,
                token.repo_id,
                str(clean.get("machine_id") or "unknown"),
                token.developer_id,
                str(clean.get("session_id") or ""),
                clean.get("parent_session_id"),
                str(clean.get("runtime") or ""),
                str(clean.get("model") or ""),
                str(clean.get("agent") or "unknown"),
                clean.get("parent_agent"),
                str(clean.get("task_id") or "unassigned"),
                str(clean.get("event_type") or "tool_call"),
                str(clean.get("tool") or ""),
                str(clean.get("summary") or "")[:240],
                files_json,
                str(clean.get("result") or "ok"),
                tokens_est,
                clean.get("tokens_status"),
                cost_val,
                now,
            )
            changed = self._exec(sql, params)
            if changed:
                inserted += 1
            else:
                duplicates += 1
        return {"accepted": len(events), "inserted": inserted, "duplicates": duplicates}

    # ---- Alert deduplication ----

    def should_send_alert(self, alert_key: str, cooldown_minutes: int = 60) -> bool:
        row = self._exec("SELECT sent_at FROM alert_log WHERE alert_key = ?", (alert_key,), fetch="one")
        if not row:
            return True
        try:
            prev = datetime.fromisoformat(str(row["sent_at"]).replace("Z", "+00:00"))
            return datetime.now(timezone.utc) - prev >= timedelta(minutes=cooldown_minutes)
        except ValueError:
            return True

    def record_alert(
        self,
        alert_key: str,
        channel: str,
        severity: str,
        title: str,
        detail: str,
        *,
        fallback_used: bool = False,
    ) -> None:
        now = _now_iso()
        existing = self._exec("SELECT alert_key FROM alert_log WHERE alert_key = ?", (alert_key,), fetch="one")
        if existing:
            self._exec(
                "UPDATE alert_log SET channel = ?, severity = ?, title = ?, detail = ?, sent_at = ?, fallback_used = ? WHERE alert_key = ?",
                (channel, severity, title, detail, now, int(fallback_used), alert_key),
            )
        else:
            self._exec(
                "INSERT INTO alert_log (alert_key, channel, severity, title, detail, sent_at, fallback_used) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (alert_key, channel, severity, title, detail, now, int(fallback_used)),
            )

    # ---- Server Snapshot (matches P2 UI API contract) ----

    def build_server_snapshot(
        self,
        *,
        repo_filter: str = "",
        role_filter: str = "",
        stage_filter: str = "",
        cat_filter: str = "",
        rule_filter: str = "",
        search_filter: str = "",
    ) -> dict[str, Any]:
        projects = self.list_projects()
        rows = self._exec("SELECT * FROM events ORDER BY ts DESC LIMIT 5000", fetch="all")

        if repo_filter:
            rows = [r for r in rows if r["repo_id"] == repo_filter]
        if role_filter:
            rows = [r for r in rows if r["agent"] == role_filter]
        if search_filter:
            q = search_filter.lower()
            rows = [
                r
                for r in rows
                if q in str(r.get("summary") or "").lower()
                or q in str(r.get("task_id") or "").lower()
                or q in str(r.get("agent") or "").lower()
                or q in str(r.get("developer_id") or "").lower()
            ]

        events_out = [
            {
                "event_id": r["event_id"],
                "ts": r["ts"],
                "repo": r["repo_id"],
                "repo_id": r["repo_id"],
                "developer_id": r["developer_id"],
                "machine_id": r["machine_id"],
                "session_id": r["session_id"],
                "runtime": r["runtime"] or "",
                "model": r["model"] or "",
                "agent": r["agent"],
                "task_id": r["task_id"],
                "event_type": r["event_type"],
                "tool": r["tool"] or "",
                "summary": r["summary"] or "",
                "result": r["result"] or "ok",
                "tokens_estimate": int(r["tokens_estimate"] or 0),
                "tokens_status": r["tokens_status"],
                "cost_usd": r["cost_usd"],
            }
            for r in rows
        ]

        blocks = [e for e in events_out if e["event_type"] == "guardrail_blocked" or e["result"] == "blocked"]
        overrides = [e for e in events_out if e["event_type"] == "enforcement_override"]
        cost_vals = [e["cost_usd"] for e in events_out if isinstance(e["cost_usd"], (int, float))]
        total_cost = round(sum(cost_vals), 4) if cost_vals else None
        recorded_tokens = sum(e["tokens_estimate"] for e in events_out if e["tokens_status"] == "recorded")

        role_counts: Counter[str] = Counter()
        dev_counts: Counter[str] = Counter()
        for e in events_out:
            if e["agent"] not in SYSTEM_AGENTS:
                role_counts[e["agent"]] += 1
            dev_counts[e["developer_id"]] += 1

        scorecard = {
            role: {
                "role": role,
                "events": cnt,
                "mistakes": 0,
                "tasks_done": 0,
                "pending_tasks": 0,
                "first_pass_rate": None,
                "status": "idle",
            }
            for role, cnt in role_counts.items()
        }

        alerts: list[dict[str, Any]] = []
        if len(blocks) >= 3:
            alerts.append(
                {
                    "id": f"blocks:{len(blocks)}",
                    "severity": "warning",
                    "title": f"Repeated guardrail blocks ({len(blocks)})",
                    "detail": f"{len(blocks)} guardrail_blocked events recorded across remote repos.",
                }
            )

        repos_out = [
            {
                "repo_id": p["repo_id"],
                "name": p["display_name"],
                "product_name": p["product_name"],
                "profile": p["profile"],
                "owner": p["owner"],
            }
            for p in projects
        ]

        return {
            "mode": "read-only-server-postgres" if self.is_postgres else "read-only-server-sqlite",
            "overview": {
                "repos_count": len(repos_out),
                "total_events": len(events_out),
                "guardrail_blocks": len(blocks),
                "enforcement_overrides": len(overrides),
                "total_cost_usd": total_cost,
                "recorded_tokens": recorded_tokens,
                "developers_count": len(dev_counts),
                "non_hook_events": sum(1 for e in events_out if not is_hook_telemetry(e["event_type"])),
            },
            "repos": repos_out,
            "attention": alerts,
            "alerts": alerts,
            "charts": {
                "events_by_role": dict(role_counts),
                "events_by_developer": dict(dev_counts),
            },
            "agent_status_counts": {"working": 0, "waiting": 0, "blocked": 0, "idle": len(scorecard), "stale": 0},
            "owner_activity": {"overrides": overrides[:50], "total_overrides": len(overrides)},
            "tasks": [],
            "events": events_out,
            "scorecard": scorecard,
            "system_scorecard": {},
            "system_meta": {},
            "guardrail_blocks": blocks,
            "enforcement_overrides": overrides,
            "mistakes": [],
        }
