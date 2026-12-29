"""Server-mode persistence store (PostgreSQL via psycopg, or SQLite for tests) with multi-tenant orgs & RBAC."""

from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from agentkit_console.reader import is_hook_telemetry

HUMAN_ROLES = ("admin", "member", "readonly")
DEFAULT_ORG_ID = "org_iitdeveloper"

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
    CREATE TABLE IF NOT EXISTS orgs (
        org_id TEXT PRIMARY KEY,
        slug TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        owner_user_id TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS users (
        user_id TEXT PRIMARY KEY,
        iam_sub TEXT,
        email TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS org_members (
        org_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'member',
        invited_by TEXT NOT NULL DEFAULT '',
        joined_at TEXT NOT NULL,
        PRIMARY KEY (org_id, user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS org_invites (
        invite_id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        email TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'member',
        token_hash TEXT UNIQUE NOT NULL,
        invited_by TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        accepted_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS projects (
        repo_id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL DEFAULT 'org_iitdeveloper',
        display_name TEXT NOT NULL,
        product_name TEXT NOT NULL,
        profile TEXT NOT NULL DEFAULT 'standard',
        owner TEXT NOT NULL DEFAULT '',
        onboarding_mode TEXT NOT NULL DEFAULT 'manual',
        github_repo_full_name TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ingest_tokens (
        token_id TEXT PRIMARY KEY,
        token_hash TEXT UNIQUE NOT NULL,
        org_id TEXT NOT NULL DEFAULT 'org_iitdeveloper',
        repo_id TEXT NOT NULL,
        developer_id TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'member',
        scope TEXT NOT NULL DEFAULT 'ingest',
        created_at TEXT NOT NULL,
        revoked_at TEXT,
        last_used_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS events (
        event_id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL DEFAULT 'org_iitdeveloper',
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
        org_id TEXT NOT NULL DEFAULT 'org_iitdeveloper',
        channel TEXT NOT NULL,
        severity TEXT NOT NULL,
        title TEXT NOT NULL,
        detail TEXT NOT NULL,
        sent_at TEXT NOT NULL,
        fallback_used INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS github_installations (
        installation_id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        account_login TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS synced_tasks (
        org_id TEXT NOT NULL,
        repo_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        risk TEXT NOT NULL DEFAULT 'Medium',
        status TEXT NOT NULL DEFAULT 'backlog',
        owner_agent TEXT NOT NULL DEFAULT 'builder',
        claimed_by TEXT NOT NULL DEFAULT 'unclaimed',
        pr_number INTEGER,
        pr_url TEXT NOT NULL DEFAULT '',
        pr_state TEXT NOT NULL DEFAULT '',
        ci_status TEXT NOT NULL DEFAULT '',
        head_sha TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL,
        PRIMARY KEY (org_id, repo_id, task_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS approval_audit (
        audit_id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        repo_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        pr_number INTEGER,
        commit_sha TEXT NOT NULL DEFAULT '',
        action TEXT NOT NULL,
        risk_level TEXT NOT NULL DEFAULT 'Medium',
        actor_email TEXT NOT NULL,
        actor_role TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '',
        github_status TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS mistakes (
        org_id TEXT NOT NULL,
        repo_id TEXT NOT NULL,
        mistake_id TEXT NOT NULL,
        ts TEXT NOT NULL,
        agent TEXT NOT NULL DEFAULT 'unknown',
        model TEXT NOT NULL DEFAULT '',
        task_id TEXT NOT NULL DEFAULT 'unassigned',
        category TEXT NOT NULL,
        severity TEXT NOT NULL DEFAULT 'medium',
        caught_by TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '',
        check_added TEXT NOT NULL DEFAULT '',
        files_json TEXT NOT NULL DEFAULT '[]',
        received_at TEXT NOT NULL,
        PRIMARY KEY (org_id, repo_id, mistake_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS feature_inbox (
        inbox_id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        repo_id TEXT NOT NULL,
        title TEXT NOT NULL,
        requirement TEXT NOT NULL,
        priority TEXT NOT NULL DEFAULT 'normal',
        status TEXT NOT NULL DEFAULT 'queued',
        created_by TEXT NOT NULL,
        claimed_by TEXT NOT NULL DEFAULT '',
        claimed_at TEXT,
        status_note TEXT NOT NULL DEFAULT '',
        updated_by_role TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS feature_inbox_events (
        event_id TEXT PRIMARY KEY,
        inbox_id TEXT NOT NULL,
        org_id TEXT NOT NULL,
        from_status TEXT NOT NULL DEFAULT '',
        to_status TEXT NOT NULL,
        actor TEXT NOT NULL,
        actor_role TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:40] or "workspace"


@dataclass(frozen=True)
class TokenRecord:
    token_id: str
    org_id: str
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

    def _ensure_column(self, table: str, col: str, ddl_type: str) -> None:
        if self.is_postgres:
            self._exec(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {ddl_type}")
            return
        cols = {r["name"] for r in self._exec(f"PRAGMA table_info({table})", fetch="all")}
        if col not in cols:
            self._exec(f"ALTER TABLE {table} ADD COLUMN {col} {ddl_type}")

    def init_schema(self) -> None:
        for stmt in SCHEMA_STATEMENTS:
            self._exec(stmt)
        # Safe migrations for pre-Phase-1 tables
        self._ensure_column("projects", "org_id", "TEXT NOT NULL DEFAULT 'org_iitdeveloper'")
        self._ensure_column("projects", "onboarding_mode", "TEXT NOT NULL DEFAULT 'manual'")
        self._ensure_column("projects", "github_repo_full_name", "TEXT NOT NULL DEFAULT ''")
        self._ensure_column("ingest_tokens", "org_id", "TEXT NOT NULL DEFAULT 'org_iitdeveloper'")
        self._ensure_column("events", "org_id", "TEXT NOT NULL DEFAULT 'org_iitdeveloper'")
        self._ensure_column("alert_log", "org_id", "TEXT NOT NULL DEFAULT 'org_iitdeveloper'")
        self._ensure_column("feature_inbox", "hq_meta_json", "TEXT NOT NULL DEFAULT ''")
        self._exec("""
            CREATE TABLE IF NOT EXISTS hq_registration_locks (
                org_id TEXT PRIMARY KEY,
                holder TEXT NOT NULL,
                until_ts TEXT NOT NULL
            )
        """)
        self.ensure_default_org()

    def close(self) -> None:
        if self._sqlite_conn is not None:
            self._sqlite_conn.close()
            self._sqlite_conn = None

    # ---- Orgs, Users, Members & Invites (Phase 1 RBAC) ----

    def ensure_default_org(self) -> dict[str, Any]:
        existing = self._exec("SELECT * FROM orgs WHERE org_id = ?", (DEFAULT_ORG_ID,), fetch="one")
        if existing:
            return existing
        now = _now_iso()
        self._exec(
            "INSERT INTO orgs (org_id, slug, name, owner_user_id, created_at) VALUES (?, ?, ?, ?, ?)",
            (DEFAULT_ORG_ID, "iitdeveloper", "IITDeveloper", "", now),
        )
        return {"org_id": DEFAULT_ORG_ID, "slug": "iitdeveloper", "name": "IITDeveloper", "owner_user_id": "", "created_at": now}

    def ensure_user_and_workspace(
        self,
        *,
        iam_sub: str,
        email: str,
        name: str,
        is_default_owner: bool = False,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        email_norm = email.strip().lower()
        now = _now_iso()
        user = self._exec("SELECT * FROM users WHERE email = ?", (email_norm,), fetch="one")
        if not user:
            uid = f"usr_{secrets.token_hex(6)}"
            self._exec(
                "INSERT INTO users (user_id, iam_sub, email, name, created_at) VALUES (?, ?, ?, ?, ?)",
                (uid, iam_sub, email_norm, name or email_norm, now),
            )
            user = {"user_id": uid, "iam_sub": iam_sub, "email": email_norm, "name": name or email_norm, "created_at": now}
        elif (iam_sub and user.get("iam_sub") != iam_sub) or (name and user.get("name") != name):
            self._exec(
                "UPDATE users SET iam_sub = COALESCE(NULLIF(?, ''), iam_sub), name = COALESCE(NULLIF(?, ''), name) WHERE user_id = ?",
                (iam_sub, name, user["user_id"]),
            )
            user["name"] = name or user["name"]

        if is_default_owner:
            mem = self._exec(
                "SELECT * FROM org_members WHERE org_id = ? AND user_id = ?",
                (DEFAULT_ORG_ID, user["user_id"]),
                fetch="one",
            )
            if not mem:
                self._exec(
                    "INSERT INTO org_members (org_id, user_id, role, invited_by, joined_at) VALUES (?, ?, 'admin', 'system', ?)",
                    (DEFAULT_ORG_ID, user["user_id"], now),
                )

        orgs = self.list_user_orgs(user["user_id"])
        if not orgs:
            self.create_org(user["user_id"], f"{(name or email_norm.split('@')[0]).strip()}'s Workspace")
            orgs = self.list_user_orgs(user["user_id"])
        return user, orgs

    def list_user_orgs(self, user_id: str) -> list[dict[str, Any]]:
        return self._exec(
            """
            SELECT o.org_id, o.slug, o.name, o.owner_user_id, o.created_at, m.role
            FROM orgs o
            JOIN org_members m ON m.org_id = o.org_id
            WHERE m.user_id = ?
            ORDER BY o.created_at ASC
            """,
            (user_id,),
            fetch="all",
        )

    def create_org(self, owner_user_id: str, name: str) -> dict[str, Any]:
        org_id = f"org_{secrets.token_hex(6)}"
        base_slug = _slugify(name)
        slug = f"{base_slug}-{secrets.token_hex(2)}"
        now = _now_iso()
        self._exec(
            "INSERT INTO orgs (org_id, slug, name, owner_user_id, created_at) VALUES (?, ?, ?, ?, ?)",
            (org_id, slug, name.strip() or "Workspace", owner_user_id, now),
        )
        self._exec(
            "INSERT INTO org_members (org_id, user_id, role, invited_by, joined_at) VALUES (?, ?, 'admin', ?, ?)",
            (org_id, owner_user_id, owner_user_id, now),
        )
        return {"org_id": org_id, "slug": slug, "name": name.strip() or "Workspace", "owner_user_id": owner_user_id, "role": "admin", "created_at": now}

    def get_membership(self, org_id: str, user_id: str) -> dict[str, Any] | None:
        return self._exec(
            "SELECT * FROM org_members WHERE org_id = ? AND user_id = ?",
            (org_id, user_id),
            fetch="one",
        )

    def list_org_members(self, org_id: str) -> list[dict[str, Any]]:
        return self._exec(
            """
            SELECT u.user_id, u.email, u.name, m.role, m.joined_at, m.invited_by
            FROM org_members m
            JOIN users u ON u.user_id = m.user_id
            WHERE m.org_id = ?
            ORDER BY m.joined_at ASC
            """,
            (org_id,),
            fetch="all",
        )

    def update_member_role(self, org_id: str, user_id: str, role: str) -> bool:
        if role not in HUMAN_ROLES:
            raise ValueError(f"Invalid role: {role}")
        if role != "admin":
            admins = self._exec("SELECT user_id FROM org_members WHERE org_id = ? AND role = 'admin'", (org_id,), fetch="all")
            if len(admins) <= 1 and any(a["user_id"] == user_id for a in admins):
                raise ValueError("Cannot demote the last admin of a workspace")
        cnt = self._exec("UPDATE org_members SET role = ? WHERE org_id = ? AND user_id = ?", (role, org_id, user_id))
        return bool(cnt)

    def remove_member(self, org_id: str, user_id: str) -> bool:
        admins = self._exec("SELECT user_id FROM org_members WHERE org_id = ? AND role = 'admin'", (org_id,), fetch="all")
        if len(admins) <= 1 and any(a["user_id"] == user_id for a in admins):
            raise ValueError("Cannot remove the last admin of a workspace")
        cnt = self._exec("DELETE FROM org_members WHERE org_id = ? AND user_id = ?", (org_id, user_id))
        return bool(cnt)

    def create_invite(self, org_id: str, email: str, role: str, invited_by: str, ttl_hours: int = 72) -> tuple[str, dict[str, Any]]:
        if role not in HUMAN_ROLES:
            raise ValueError(f"Invalid role: {role}")
        invite_id = f"inv_{secrets.token_hex(6)}"
        raw_token = f"aki_{secrets.token_urlsafe(24)}"
        expires_at = (datetime.now(timezone.utc) + timedelta(hours=ttl_hours)).isoformat()
        email_norm = email.strip().lower()
        self._exec(
            "INSERT INTO org_invites (invite_id, org_id, email, role, token_hash, invited_by, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (invite_id, org_id, email_norm, role, hash_token(raw_token), invited_by, expires_at),
        )
        return raw_token, {"invite_id": invite_id, "org_id": org_id, "email": email_norm, "role": role, "expires_at": expires_at}

    def list_invites(self, org_id: str) -> list[dict[str, Any]]:
        return self._exec(
            "SELECT invite_id, org_id, email, role, invited_by, expires_at, accepted_at FROM org_invites WHERE org_id = ? ORDER BY expires_at DESC",
            (org_id,),
            fetch="all",
        )

    def accept_invite(self, raw_token: str, user_id: str, user_email: str) -> dict[str, Any] | None:
        inv = self._exec("SELECT * FROM org_invites WHERE token_hash = ?", (hash_token(raw_token),), fetch="one")
        if not inv or inv.get("accepted_at") is not None:
            return None
        if inv["expires_at"] < _now_iso():
            return None
        if inv["email"] and inv["email"] != user_email.strip().lower():
            return None
        now = _now_iso()
        existing = self.get_membership(inv["org_id"], user_id)
        if not existing:
            self._exec(
                "INSERT INTO org_members (org_id, user_id, role, invited_by, joined_at) VALUES (?, ?, ?, ?, ?)",
                (inv["org_id"], user_id, inv["role"], inv["invited_by"], now),
            )
        self._exec("UPDATE org_invites SET accepted_at = ? WHERE invite_id = ?", (now, inv["invite_id"]))
        return {"org_id": inv["org_id"], "role": inv["role"]}

    # ---- Projects ----

    def upsert_project(
        self,
        repo_id: str,
        display_name: str,
        product_name: str = "",
        profile: str = "standard",
        owner: str = "",
        *,
        org_id: str = DEFAULT_ORG_ID,
        onboarding_mode: str = "manual",
        github_repo_full_name: str = "",
    ) -> dict[str, Any]:
        now = _now_iso()
        prod = product_name or display_name
        existing = self._exec("SELECT repo_id, org_id FROM projects WHERE repo_id = ?", (repo_id,), fetch="one")
        if existing:
            self._exec(
                """
                UPDATE projects
                SET display_name = ?, product_name = ?, profile = ?, owner = ?, onboarding_mode = ?, github_repo_full_name = ?
                WHERE repo_id = ? AND org_id = ?
                """,
                (display_name, prod, profile, owner, onboarding_mode, github_repo_full_name, repo_id, org_id),
            )
        else:
            self._exec(
                """
                INSERT INTO projects (repo_id, org_id, display_name, product_name, profile, owner, onboarding_mode, github_repo_full_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (repo_id, org_id, display_name, prod, profile, owner, onboarding_mode, github_repo_full_name, now),
            )
        return {
            "repo_id": repo_id,
            "org_id": org_id,
            "display_name": display_name,
            "product_name": prod,
            "profile": profile,
            "owner": owner,
            "onboarding_mode": onboarding_mode,
            "github_repo_full_name": github_repo_full_name,
        }

    def delete_project(self, org_id: str, repo_id: str) -> bool:
        cnt = self._exec("DELETE FROM projects WHERE org_id = ? AND repo_id = ?", (org_id, repo_id))
        return bool(cnt)

    def list_projects(self, org_id: str | None = None) -> list[dict[str, Any]]:
        if org_id:
            return self._exec("SELECT * FROM projects WHERE org_id = ? ORDER BY repo_id ASC", (org_id,), fetch="all")
        return self._exec("SELECT * FROM projects ORDER BY repo_id ASC", fetch="all")

    # ---- Scoped write-only ingest tokens ----

    def create_token(
        self,
        repo_id: str,
        developer_id: str,
        role: str = "member",
        scope: str = "ingest",
        *,
        org_id: str = DEFAULT_ORG_ID,
    ) -> tuple[str, dict[str, Any]]:
        token_id = f"tok_{secrets.token_hex(6)}"
        raw_token = f"akc_{secrets.token_urlsafe(32)}"
        now = _now_iso()
        proj = self._exec("SELECT repo_id, org_id FROM projects WHERE repo_id = ?", (repo_id,), fetch="one")
        if not proj:
            self.upsert_project(repo_id, repo_id, org_id=org_id)
        elif proj["org_id"] != org_id:
            # repo_id is globally unique: never mint a token for another workspace's project.
            raise PermissionError(f"Project '{repo_id}' belongs to another workspace")
        self._exec(
            """
            INSERT INTO ingest_tokens (token_id, token_hash, org_id, repo_id, developer_id, role, scope, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (token_id, hash_token(raw_token), org_id, repo_id, developer_id, role, scope, now),
        )
        return raw_token, {
            "token_id": token_id,
            "org_id": org_id,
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
            "SELECT token_id, org_id, repo_id, developer_id, role, scope, revoked_at FROM ingest_tokens WHERE token_hash = ?",
            (hash_token(raw_token),),
            fetch="one",
        )
        if not row or row["revoked_at"] is not None or row["scope"] != "ingest":
            return None
        self._exec("UPDATE ingest_tokens SET last_used_at = ? WHERE token_id = ?", (_now_iso(), row["token_id"]))
        return TokenRecord(
            token_id=row["token_id"],
            org_id=row.get("org_id") or DEFAULT_ORG_ID,
            repo_id=row["repo_id"],
            developer_id=row["developer_id"],
            role=row["role"],
            scope=row["scope"],
            revoked_at=row["revoked_at"],
        )

    def revoke_token(self, token_id: str, *, org_id: str | None = None) -> bool:
        if org_id:
            count = self._exec(
                "UPDATE ingest_tokens SET revoked_at = ? WHERE token_id = ? AND org_id = ? AND revoked_at IS NULL",
                (_now_iso(), token_id, org_id),
            )
        else:
            count = self._exec(
                "UPDATE ingest_tokens SET revoked_at = ? WHERE token_id = ? AND revoked_at IS NULL",
                (_now_iso(), token_id),
            )
        return bool(count)

    def rotate_token(self, token_id: str, *, org_id: str | None = None) -> tuple[str, dict[str, Any]] | None:
        row = self._exec(
            "SELECT token_id, org_id, repo_id, developer_id, role, scope FROM ingest_tokens WHERE token_id = ?",
            (token_id,),
            fetch="one",
        )
        if not row or (org_id and row.get("org_id") != org_id):
            return None
        self.revoke_token(token_id, org_id=row.get("org_id"))
        return self.create_token(row["repo_id"], row["developer_id"], role=row["role"], scope=row["scope"], org_id=row.get("org_id") or DEFAULT_ORG_ID)

    def list_tokens(self, org_id: str | None = None) -> list[dict[str, Any]]:
        if org_id:
            return self._exec(
                "SELECT token_id, org_id, repo_id, developer_id, role, scope, created_at, revoked_at, last_used_at FROM ingest_tokens WHERE org_id = ? ORDER BY created_at DESC",
                (org_id,),
                fetch="all",
            )
        return self._exec(
            "SELECT token_id, org_id, repo_id, developer_id, role, scope, created_at, revoked_at, last_used_at FROM ingest_tokens ORDER BY created_at DESC",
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
            sql = (
                """
                INSERT INTO events (
                    event_id, org_id, schema_version, ts, repo_id, machine_id, developer_id,
                    session_id, parent_session_id, runtime, model, agent, parent_agent,
                    task_id, event_type, tool, summary, files_json, result,
                    tokens_estimate, tokens_status, cost_usd, received_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (event_id) DO NOTHING
                """
            )
            params = (
                event_id,
                token.org_id,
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

    def ingest_mistakes(self, token: TokenRecord, mistakes: list[dict[str, Any]]) -> int:
        """Store mistakes under the token's org/repo (payload identity ignored). Returns rows in the
        request that are now stored, counting ones that already were."""
        now = _now_iso()
        for m in mistakes:
            self._exec(
                """
                INSERT INTO mistakes (org_id, repo_id, mistake_id, ts, agent, model, task_id, category, severity,
                                      caught_by, description, check_added, files_json, received_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (org_id, repo_id, mistake_id) DO NOTHING
                """,
                (token.org_id, token.repo_id, m["mistake_id"], m["ts"], str(m.get("agent") or "unknown"),
                 str(m.get("model") or ""), str(m.get("task") or "unassigned"), m["category"],
                 str(m.get("severity") or "medium"), str(m.get("caught_by") or ""),
                 str(m.get("description") or ""), str(m.get("check_added") or ""),
                 json.dumps(m.get("files") or []), now),
            )
        return len(mistakes)

    def list_mistakes(self, *, org_id: str | None, repo_id: str = "") -> list[dict[str, Any]]:
        """Mistakes for one org (None means every org, matching the events query), optionally one repo."""
        clauses: list[str] = []
        params: tuple[Any, ...] = ()
        if org_id is not None:
            clauses.append("org_id = ?")
            params += (org_id,)
        if repo_id:
            clauses.append("repo_id = ?")
            params += (repo_id,)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._exec(f"SELECT * FROM mistakes{where} ORDER BY ts DESC", params, fetch="all") or []
        return [dict(r) for r in rows]

    # ---- GitHub App Installations & Synced Tasks (Phase 2) ----

    def upsert_github_installation(self, installation_id: str, org_id: str, account_login: str = "") -> dict[str, Any]:
        now = _now_iso()
        existing = self._exec("SELECT installation_id FROM github_installations WHERE installation_id = ?", (installation_id,), fetch="one")
        if existing:
            self._exec(
                "UPDATE github_installations SET org_id = ?, account_login = ? WHERE installation_id = ?",
                (org_id, account_login, installation_id),
            )
        else:
            self._exec(
                "INSERT INTO github_installations (installation_id, org_id, account_login, created_at) VALUES (?, ?, ?, ?)",
                (installation_id, org_id, account_login, now),
            )
        return {"installation_id": installation_id, "org_id": org_id, "account_login": account_login}

    def list_github_installations(self, org_id: str) -> list[dict[str, Any]]:
        return self._exec("SELECT * FROM github_installations WHERE org_id = ? ORDER BY created_at DESC", (org_id,), fetch="all")

    def get_github_installation_by_id(self, installation_id: str) -> dict[str, Any] | None:
        return self._exec("SELECT * FROM github_installations WHERE installation_id = ?", (installation_id,), fetch="one")

    def replace_synced_tasks(self, org_id: str, repo_id: str, tasks: list[dict[str, Any]]) -> int:
        now = _now_iso()
        self._exec("DELETE FROM synced_tasks WHERE org_id = ? AND repo_id = ?", (org_id, repo_id))
        for t in tasks:
            self._exec(
                """
                INSERT INTO synced_tasks (
                    org_id, repo_id, task_id, title, risk, status, owner_agent, claimed_by,
                    pr_number, pr_url, pr_state, ci_status, head_sha, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    org_id,
                    repo_id,
                    str(t["task_id"]),
                    str(t.get("title") or t["task_id"]),
                    str(t.get("risk") or "Medium"),
                    str(t.get("status") or "backlog"),
                    str(t.get("owner_agent") or "builder"),
                    str(t.get("claimed_by") or "unclaimed"),
                    t.get("pr_number"),
                    str(t.get("pr_url") or ""),
                    str(t.get("pr_state") or ""),
                    str(t.get("ci_status") or ""),
                    str(t.get("head_sha") or ""),
                    now,
                ),
            )
        return len(tasks)

    def list_synced_tasks(self, org_id: str | None = None) -> list[dict[str, Any]]:
        if org_id:
            return self._exec("SELECT * FROM synced_tasks WHERE org_id = ? ORDER BY task_id ASC", (org_id,), fetch="all")
        return self._exec("SELECT * FROM synced_tasks ORDER BY task_id ASC", fetch="all")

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
        org_id: str = DEFAULT_ORG_ID,
        fallback_used: bool = False,
    ) -> None:
        now = _now_iso()
        existing = self._exec("SELECT alert_key FROM alert_log WHERE alert_key = ?", (alert_key,), fetch="one")
        if existing:
            self._exec(
                "UPDATE alert_log SET org_id = ?, channel = ?, severity = ?, title = ?, detail = ?, sent_at = ?, fallback_used = ? WHERE alert_key = ?",
                (org_id, channel, severity, title, detail, now, int(fallback_used), alert_key),
            )
        else:
            self._exec(
                "INSERT INTO alert_log (alert_key, org_id, channel, severity, title, detail, sent_at, fallback_used) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (alert_key, org_id, channel, severity, title, detail, now, int(fallback_used)),
            )

    # ---- Server Snapshot (org-scoped, matches P2 UI API contract) ----

    def build_server_snapshot(
        self,
        *,
        org_id: str | None = None,
        repo_filter: str = "",
        role_filter: str = "",
        stage_filter: str = "",
        cat_filter: str = "",
        rule_filter: str = "",
        search_filter: str = "",
    ) -> dict[str, Any]:
        projects = self.list_projects(org_id=org_id)
        if org_id:
            rows = self._exec("SELECT * FROM events WHERE org_id = ? ORDER BY ts DESC LIMIT 5000", (org_id,), fetch="all")
        else:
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
                "org_id": r.get("org_id") or DEFAULT_ORG_ID,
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
        role_models: dict[str, dict[str, dict[str, Any]]] = {}
        sys_counts: Counter[str] = Counter()
        dev_counts: Counter[str] = Counter()
        attributed_roles = 0
        for e in events_out:
            ag = e["agent"]
            if ag in SYSTEM_AGENTS or ag in {"", "unknown"}:
                sys_counts[ag or "unknown"] += 1
            else:
                role_counts[ag] += 1
                attributed_roles += 1
                mdl = e["model"] or "unrecorded"
                m_entry = role_models.setdefault(ag, {}).setdefault(mdl, {"model": mdl, "events": 0, "mistakes": 0, "tokens_recorded": None})
                m_entry["events"] += 1
                if e["tokens_status"] == "recorded":
                    m_entry["tokens_recorded"] = (m_entry["tokens_recorded"] or 0) + e["tokens_estimate"]
            dev_counts[e["developer_id"]] += 1

        alerts: list[dict[str, Any]] = []
        if len(blocks) >= 3:
            alerts.append(
                {
                    "id": f"blocks:{org_id or 'all'}:{len(blocks)}",
                    "severity": "warning",
                    "title": f"Repeated guardrail blocks ({len(blocks)})",
                    "detail": f"{len(blocks)} guardrail_blocked events recorded.",
                }
            )

        raw_tasks = self.list_synced_tasks(org_id=org_id)
        if repo_filter:
            raw_tasks = [t for t in raw_tasks if t["repo_id"] == repo_filter]
        if role_filter:
            raw_tasks = [t for t in raw_tasks if t["owner_agent"] == role_filter]
        if stage_filter:
            raw_tasks = [t for t in raw_tasks if t["status"] == stage_filter]
        if search_filter:
            q_s = search_filter.lower()
            raw_tasks = [t for t in raw_tasks if q_s in t["task_id"].lower() or q_s in t["title"].lower()]

        tasks_out = [
            {
                "task_id": t["task_id"],
                "repo": t["repo_id"],
                "repo_id": t["repo_id"],
                "title": t["title"],
                "risk": t["risk"],
                "status": t["status"],
                "owner_agent": t["owner_agent"],
                "claimed_by": t["claimed_by"],
                "pr_number": t.get("pr_number"),
                "pr_url": t.get("pr_url") or "",
                "pr_state": t.get("pr_state") or "",
                "ci_status": t.get("ci_status") or "",
                "head_sha": t.get("head_sha") or "",
                "age_label": "synced",
            }
            for t in raw_tasks
        ]
        for t in tasks_out:
            if t["status"] in ("waiting-owner", "waiting-review"):
                alerts.append(
                    {
                        "id": f"task:{t['repo_id']}:{t['task_id']}",
                        "kind": t["status"],
                        "severity": "warning" if t["status"] == "waiting-owner" else "info",
                        "title": f"{t['task_id']} ({t['repo_id']})",
                        "detail": f"{'Needs your decision' if t['status'] == 'waiting-owner' else 'Waiting review'} · {t['title']}",
                        "pr_url": t["pr_url"],
                        "pr_number": t.get("pr_number"),
                        "commit_sha": t.get("head_sha") or "",
                        "risk": t["risk"],
                        "task_id": t["task_id"],
                        "repo": t["repo_id"],
                        "repo_id": t["repo_id"],
                    }
                )

        q_counts = Counter(t["status"] for t in tasks_out)
        tasks_per_role: dict[str, dict[str, int]] = {}
        for t in tasks_out:
            ag = t["owner_agent"] or "unclaimed"
            row_t = tasks_per_role.setdefault(ag, {"done": 0, "active": 0, "waiting": 0, "backlog": 0})
            if t["status"] == "done":
                row_t["done"] += 1
            elif t["status"] in ("in-progress", "review"):
                row_t["active"] += 1
            elif t["status"] in ("waiting-owner", "waiting-review"):
                row_t["waiting"] += 1
            else:
                row_t["backlog"] += 1

        mistake_rows = self.list_mistakes(org_id=org_id, repo_id=repo_filter)
        if role_filter:
            mistake_rows = [m for m in mistake_rows if m["agent"] == role_filter]
        mistakes_out = [
            {
                "mistake_id": m["mistake_id"], "ts": m["ts"], "repo_id": m["repo_id"], "repo": m["repo_id"],
                "agent": m["agent"], "model": m["model"] or "unspecified", "runtime": "",
                "task_id": m["task_id"], "category": m["category"], "severity": m["severity"],
                "files": json.loads(m["files_json"] or "[]"), "caught_by": m["caught_by"],
                "description": m["description"], "check_added": m["check_added"],
            }
            for m in mistake_rows
        ]
        mistakes_per_agent = Counter(m["agent"] for m in mistakes_out)
        all_roles = sorted(set(role_counts.keys()) | set(tasks_per_role.keys()) | set(mistakes_per_agent.keys()))
        scorecard_list = []
        for ag in all_roles:
            t_done = tasks_per_role.get(ag, {}).get("done", 0)
            t_pend = sum(tasks_per_role.get(ag, {}).get(k, 0) for k in ("active", "waiting", "backlog"))
            last_ev = next((e["ts"] for e in events_out if e["agent"] == ag), "")
            scorecard_list.append(
                {
                    "agent": ag,
                    "role": ag,
                    "status": "waiting" if tasks_per_role.get(ag, {}).get("waiting", 0) > 0 else "idle",
                    "status_duration_label": "idle",
                    "events": role_counts.get(ag, 0),
                    "mistakes": mistakes_per_agent.get(ag, 0),
                    "tasks_done": t_done,
                    "pending_count": t_pend,
                    "completed_week": t_done,
                    "health_pct": None,
                    "first_pass_pct": None,
                    "current_task": "—",
                    "current_stage": "idle",
                    "last_activity_label": last_ev[:16].replace("T", " ") if last_ev else "—",
                    "models": list(role_models.get(ag, {}).values()),
                }
            )

        system_scorecard_list = [{"agent": k, "events": v} for k, v in sorted(sys_counts.items())]
        attr_pct = round((attributed_roles * 100.0) / len(events_out), 1) if events_out else None
        attr_obj = {"actions": len(events_out), "role_pct": attr_pct, "action_task_pct": attr_pct}

        repos_out = [
            {
                "repo_id": p["repo_id"],
                "org_id": p.get("org_id") or DEFAULT_ORG_ID,
                "name": p["display_name"],
                "product_name": p["product_name"],
                "profile": p["profile"],
                "setup_level": str(p.get("profile") or "standard").capitalize(),
                "sellable_status": "not set up",
                "sellable_done": 0,
                "sellable_total": 0,
                "role_attributed_pct": attr_pct,
                "open_tasks_count": sum(1 for t in tasks_out if t["repo_id"] == p["repo_id"] and t["status"] != "done"),
                "owner": p["owner"],
                "onboarding_mode": p.get("onboarding_mode") or "manual",
                "github_repo_full_name": p.get("github_repo_full_name") or "",
                "path": p.get("github_repo_full_name") or "remote",
                "has_state_db": True,
            }
            for p in projects
        ]

        has_tok = any(e["tokens_status"] == "recorded" for e in events_out)
        owner_summary = {"events": len(overrides), "latest_task": overrides[0]["task_id"] if overrides else "—"}

        task_verdicts: dict[tuple[str, str], list[str]] = {}
        for ev in reversed(events_out):
            if ev["event_type"] == "review_verdict" and ev["task_id"] not in ("", "unassigned"):
                task_verdicts.setdefault((ev["repo_id"], ev["task_id"]), []).append(ev["result"])
        first_pass_ok = sum(1 for vlist in task_verdicts.values() if vlist and vlist[0] == "approved")
        first_pass_pct = round(first_pass_ok * 100.0 / len(task_verdicts), 1) if task_verdicts else None

        return {
            "mode": "read-only-server-postgres" if self.is_postgres else "read-only-server-sqlite",
            "overview": {
                "repos_count": len(repos_out),
                "total_events": len(events_out),
                "action_events": sum(1 for e in events_out if not is_hook_telemetry(e["event_type"])),
                "hook_events": sum(1 for e in events_out if is_hook_telemetry(e["event_type"])),
                "open_tasks": sum(q_counts[k] for k in ("backlog", "in-progress", "review", "waiting-review", "waiting-owner")),
                "waiting_owner_tasks": q_counts["waiting-owner"],
                "waiting_review_tasks": q_counts["waiting-review"],
                "done_tasks": q_counts["done"],
                "first_pass_pct": first_pass_pct,
                "guardrail_blocks": len(blocks),
                "enforcement_overrides": len(overrides),
                "mistakes": len(mistakes_out),
                "has_token_data": has_tok,
                "tokens_recorded": recorded_tokens if has_tok else None,
                "cost_usd": total_cost,
                "role_attributed_pct": attr_pct,
                "action_task_attributed_pct": attr_pct,
                "attribution": {"all": attr_obj, "pre_fix": {"role_pct": None}, "post_fix": attr_obj},
                "developers_count": len(dev_counts),
            },
            "repos": repos_out,
            "attention": alerts,
            "alerts": alerts,
            "charts": {
                "timeline": [],
                "attribution_trend": [],
                "mistake_categories": [
                    {"category": cat, "count": cnt,
                     "high_critical": sum(1 for m in mistakes_out if m["category"] == cat and m["severity"] in ("high", "critical"))}
                    for cat, cnt in Counter(m["category"] for m in mistakes_out).most_common()
                ],
                "blocks_vs_overrides": [],
                "tasks_per_agent": [{"agent": ag, **c} for ag, c in tasks_per_role.items()],
                "cost_per_task": [],
                "pipeline_stages": {k: q_counts[k] for k in ("backlog", "in-progress", "review", "waiting-review", "waiting-owner", "done")},
                "events_by_role": dict(role_counts),
                "events_by_developer": dict(dev_counts),
            },
            "agent_status_counts": {"working": 0, "waiting": sum(1 for s in scorecard_list if s["status"] == "waiting"), "blocked": 0, "idle": sum(1 for s in scorecard_list if s["status"] == "idle"), "stale": 0},
            "owner_activity": owner_summary,
            "tasks": tasks_out,
            "events": events_out,
            "scorecard": scorecard_list,
            "system_scorecard": system_scorecard_list,
            "system_meta": {"legacy_unattributed": 0, "post_fix_unattributed": sys_counts.get("unknown", 0), "stale_sessions": 0},
            "guardrail_blocks": blocks,
            "enforcement_overrides": overrides,
            "mistakes": mistakes_out,
            "approval_audit": self.list_approval_audit(org_id=org_id),
        }

    # ---- Phase 4 Audited UI Approvals ----

    def record_approval_audit(
        self,
        *,
        org_id: str,
        repo_id: str,
        task_id: str,
        pr_number: int | None,
        commit_sha: str,
        action: str,
        risk_level: str,
        actor_email: str,
        actor_role: str,
        reason: str = "",
        github_status: str = "",
    ) -> dict[str, Any]:
        audit_id = f"aud_{secrets.token_hex(6)}"
        now = _now_iso()
        self._exec(
            """
            INSERT INTO approval_audit (
                audit_id, org_id, repo_id, task_id, pr_number, commit_sha,
                action, risk_level, actor_email, actor_role, reason, github_status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (audit_id, org_id, repo_id, task_id, pr_number, commit_sha, action, risk_level, actor_email, actor_role, reason, github_status, now),
        )
        new_status = "done" if action == "approve" else "in-progress"
        self._exec(
            "UPDATE synced_tasks SET status = ?, updated_at = ? WHERE org_id = ? AND repo_id = ? AND task_id = ?",
            (new_status, now, org_id, repo_id, task_id),
        )
        return {
            "audit_id": audit_id,
            "org_id": org_id,
            "repo_id": repo_id,
            "task_id": task_id,
            "pr_number": pr_number,
            "commit_sha": commit_sha,
            "action": action,
            "risk_level": risk_level,
            "actor_email": actor_email,
            "actor_role": actor_role,
            "reason": reason,
            "github_status": github_status,
            "created_at": now,
        }

    def list_approval_audit(self, org_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if org_id:
            return self._exec(
                "SELECT * FROM approval_audit WHERE org_id = ? ORDER BY created_at DESC LIMIT ?",
                (org_id, limit),
                fetch="all",
            )
        return self._exec("SELECT * FROM approval_audit ORDER BY created_at DESC LIMIT ?", (limit,), fetch="all")

    # ---- CEO Feature Inbox Queue ----

    def create_inbox_item(
        self,
        *,
        org_id: str,
        repo_id: str,
        title: str,
        requirement: str,
        priority: str = "normal",
        created_by: str,
    ) -> dict[str, Any]:
        inbox_id = f"req_{secrets.token_hex(5)}"
        now = _now_iso()
        self._exec(
            """
            INSERT INTO feature_inbox (
                inbox_id, org_id, repo_id, title, requirement, priority, status,
                created_by, claimed_by, status_note, updated_by_role, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, '', '', 'admin', ?, ?)
            """,
            (inbox_id, org_id, repo_id, title.strip(), requirement.strip(), priority, created_by, now, now),
        )
        self._record_inbox_event(inbox_id, org_id, "", "queued", created_by, "admin", "Created")
        return self.get_inbox_item(inbox_id, org_id=org_id) or {}

    def create_hq_inbox(self, *, org_id: str, request_id: str, repo_id: str,
                        title: str, requirement: str, priority: str, created_by: str,
                        placement: str, sprint_id: str, owner: str, registration_mode: str = "direct",
                        assigned_developer: str = "") -> dict[str, Any]:
        # Deterministic request ID scoped to the authenticated workspace.
        inbox_id = "req_" + hashlib.sha256(f"{org_id}:{request_id}".encode()).hexdigest()[:32]
        meta = {"placement": placement, "sprint_id": sprint_id, "owner": owner,
                "registration_status": "pending", "dispatch_allowed": False}
        if registration_mode == "agent":
            meta.update(registration_mode="agent", request_id=inbox_id, requested_sprint_id=sprint_id,
                        assigned_developer=assigned_developer, evidence_source="receiving_agent")
        now = _now_iso()
        count = self._exec("""
            INSERT INTO feature_inbox
             (inbox_id, org_id, repo_id, title, requirement, priority, status, created_by,
              status_note, updated_by_role, created_at, updated_at, hq_meta_json)
             VALUES (?, ?, ?, ?, ?, ?, 'needs_info', ?, 'Registration pending', 'admin', ?, ?, ?)
             ON CONFLICT (inbox_id) DO NOTHING
        """, (inbox_id, org_id, repo_id, title, requirement, priority, created_by,
              now, now, json.dumps(meta, sort_keys=True)))
        item = self.get_inbox_item(inbox_id, org_id=org_id)
        if not item:
            raise ValueError("HQ request ID collision")
        actual = self.hq_meta(item)
        expected = (repo_id, title, requirement, priority, placement, sprint_id, owner)
        current = (item["repo_id"], item["title"], item["requirement"], item["priority"],
                   actual.get("placement"), actual.get("requested_sprint_id", actual.get("sprint_id")), actual.get("owner"))
        if current != expected or actual.get("registration_mode", "direct") != registration_mode or (registration_mode == "agent" and actual.get("assigned_developer") != assigned_developer):
            raise ValueError("Request ID already used for a different task")
        if count:
            self._record_inbox_event(inbox_id, org_id, "", "needs_info", created_by, "admin", "Registration pending")
        return item

    @staticmethod
    def hq_meta(item: dict[str, Any]) -> dict[str, Any]:
        try:
            parsed = json.loads(item.get("hq_meta_json") or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except (ValueError, TypeError):
            return {}

    def hq_lock(self, org_id: str, holder: str) -> bool:
        # One registration writer per workspace across Console processes.
        now = _now_iso()
        expires = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
        count = self._exec("""
            INSERT INTO hq_registration_locks (org_id, holder, until_ts) VALUES (?, ?, ?)
            ON CONFLICT(org_id) DO UPDATE SET holder = excluded.holder, until_ts = excluded.until_ts
            WHERE hq_registration_locks.until_ts < ?
        """, (org_id, holder, expires, now))
        return bool(count)

    def hq_lock_owned(self, org_id: str, holder: str) -> bool:
        row = self._exec("SELECT holder, until_ts FROM hq_registration_locks WHERE org_id = ?",
                         (org_id,), fetch="one")
        return bool(row and row["holder"] == holder and row["until_ts"] > _now_iso())

    def hq_unlock(self, org_id: str, holder: str) -> None:
        self._exec("DELETE FROM hq_registration_locks WHERE org_id = ? AND holder = ?", (org_id, holder))

    def save_hq_meta(self, inbox_id: str, org_id: str, meta: dict[str, Any]) -> None:
        self._exec("UPDATE feature_inbox SET hq_meta_json = ?, updated_at = ? WHERE inbox_id = ? AND org_id = ?",
                   (json.dumps(meta, sort_keys=True), _now_iso(), inbox_id, org_id))

    def finish_hq_registration(self, inbox_id: str, org_id: str, meta: dict[str, Any], note: str,
                               actor: str) -> dict[str, Any]:
        status = "queued" if meta.get("registration_status") == "registered" and meta.get("dispatch_allowed") is True else "needs_info"
        old = self.get_inbox_item(inbox_id, org_id=org_id)
        if not old:
            raise ValueError("HQ request no longer exists")
        count = self._exec("""
            UPDATE feature_inbox SET hq_meta_json = ?, status = ?, status_note = ?,
                updated_by_role = 'admin', updated_at = ?
            WHERE inbox_id = ? AND org_id = ? AND status IN ('needs_info','queued') AND claimed_by = ''
        """, (json.dumps(meta, sort_keys=True), status, note, _now_iso(), inbox_id, org_id))
        if count:
            self._record_inbox_event(inbox_id, org_id, old["status"], status, actor, "admin", note)
        return self.get_inbox_item(inbox_id, org_id=org_id) or {}

    def cas_agent_registration(self, item: dict[str, Any], meta: dict[str, Any], *,
                               actor: str, status: str = "needs_info", note: str, actor_role: str = "agent") -> dict[str, Any] | None:
        """Atomic compare-and-set of the exact previous metadata/claim state."""
        now = _now_iso()
        claimed = actor if status == "in_progress" else item["claimed_by"]
        count = self._exec("""
            UPDATE feature_inbox SET hq_meta_json = ?, status = ?, status_note = ?,
                claimed_by = ?, claimed_at = ?, updated_by_role = ?, updated_at = ?
            WHERE inbox_id = ? AND org_id = ? AND repo_id = ? AND status = ?
                AND claimed_by = ? AND hq_meta_json = ?
        """, (json.dumps(meta, sort_keys=True), status, note, claimed,
              now if status == "in_progress" else item.get("claimed_at"), actor_role, now, item["inbox_id"],
              item["org_id"], item["repo_id"], item["status"], item["claimed_by"], item["hq_meta_json"]))
        if not count:
            return None
        self._record_inbox_event(item["inbox_id"], item["org_id"], item["status"], status, actor, actor_role, note)
        return self.get_inbox_item(item["inbox_id"], org_id=item["org_id"])

    def hq_specialists(self, org_id: str, telemetry_repo: str) -> list[dict[str, Any]]:
        definitions = [("hq-operations","HQ / Operations"), ("marketing","Marketing"),
                       ("sales","Sales"), ("engineering-architect","Engineering Architect"), ("finance","Finance")]
        result = []
        for key, label in definitions:
            event = None
            if telemetry_repo:
                event = self._exec("""
                    SELECT task_id, received_at FROM events WHERE org_id = ? AND repo_id = ?
                      AND agent = ? ORDER BY received_at DESC LIMIT 1
                """, (org_id, telemetry_repo, "hq:" + key), fetch="one")
            activity = "unknown"
            if event:
                try:
                    elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(event["received_at"])).total_seconds()
                    if elapsed >= 0:
                        activity = "observed" if elapsed <= 900 else "stale"
                except (ValueError, TypeError):
                    pass
            result.append({"id": key, "label": label, "configured": True,
                           "activity": activity,
                           "last_observed": event.get("received_at") if event else None,
                           "task_id": event.get("task_id") if event else None})
        return result

    def _record_inbox_event(
        self,
        inbox_id: str,
        org_id: str,
        from_status: str,
        to_status: str,
        actor: str,
        actor_role: str,
        note: str = "",
    ) -> None:
        self._exec(
            """
            INSERT INTO feature_inbox_events (
                event_id, inbox_id, org_id, from_status, to_status, actor, actor_role, note, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"iev_{secrets.token_hex(6)}", inbox_id, org_id, from_status, to_status, actor, actor_role, note.strip(), _now_iso()),
        )

    def list_inbox_events(self, inbox_id: str, *, org_id: str) -> list[dict[str, Any]]:
        return self._exec(
            "SELECT * FROM feature_inbox_events WHERE inbox_id = ? AND org_id = ? ORDER BY created_at ASC",
            (inbox_id, org_id),
            fetch="all",
        )

    def get_inbox_item(self, inbox_id: str, *, org_id: str | None = None) -> dict[str, Any] | None:
        if org_id:
            return self._exec("SELECT * FROM feature_inbox WHERE inbox_id = ? AND org_id = ?", (inbox_id, org_id), fetch="one")
        return self._exec("SELECT * FROM feature_inbox WHERE inbox_id = ?", (inbox_id,), fetch="one")

    def list_inbox_items(
        self,
        *,
        org_id: str,
        repo_id: str = "",
        status: str = "",
    ) -> list[dict[str, Any]]:
        rows = self._exec("SELECT * FROM feature_inbox WHERE org_id = ? ORDER BY created_at DESC", (org_id,), fetch="all")
        if repo_id:
            rows = [r for r in rows if r["repo_id"] == repo_id]
        if status:
            rows = [r for r in rows if r["status"] == status]
        return rows

    def claim_inbox_item(self, inbox_id: str, *, org_id: str, repo_id: str, claimed_by: str) -> dict[str, Any] | None:
        now = _now_iso()
        cnt = self._exec(
            """
            UPDATE feature_inbox
            SET status = 'in_progress', claimed_by = ?, claimed_at = ?, updated_by_role = 'agent', updated_at = ?
            WHERE inbox_id = ? AND org_id = ? AND repo_id = ? AND status = 'queued'
            """,
            (claimed_by, now, now, inbox_id, org_id, repo_id),
        )
        if not cnt:
            return None
        self._record_inbox_event(inbox_id, org_id, "queued", "in_progress", claimed_by, "agent", "Claimed")
        return self.get_inbox_item(inbox_id, org_id=org_id)

    def requeue_inbox_item(self, inbox_id: str, *, org_id: str, actor: str, note: str = "Requeued by admin") -> dict[str, Any] | None:
        cur = self.get_inbox_item(inbox_id, org_id=org_id)
        if not cur:
            return None
        now = _now_iso()
        self._exec(
            """
            UPDATE feature_inbox
            SET status = 'queued', claimed_by = '', claimed_at = NULL, status_note = ?, updated_by_role = 'admin', updated_at = ?
            WHERE inbox_id = ? AND org_id = ?
            """,
            (note.strip(), now, inbox_id, org_id),
        )
        self._record_inbox_event(inbox_id, org_id, cur["status"], "queued", actor, "admin", note)
        return self.get_inbox_item(inbox_id, org_id=org_id)

    def update_inbox_status(
        self,
        inbox_id: str,
        *,
        org_id: str,
        repo_id: str | None = None,
        status: str,
        note: str = "",
        role: str = "",
        actor: str = "",
    ) -> dict[str, Any] | None:
        if status not in {"queued", "in_progress", "needs_info", "rejected", "done"}:
            raise ValueError("Invalid inbox status")
        cur = self.get_inbox_item(inbox_id, org_id=org_id)
        if not cur or (repo_id and cur["repo_id"] != repo_id):
            return None
        now = _now_iso()
        self._exec(
            "UPDATE feature_inbox SET status = ?, status_note = ?, updated_by_role = ?, updated_at = ? WHERE inbox_id = ? AND org_id = ?",
            (status, note.strip(), role.strip(), now, inbox_id, org_id),
        )
        self._record_inbox_event(inbox_id, org_id, cur["status"], status, actor or role or "agent", role or "agent", note)
        return self.get_inbox_item(inbox_id, org_id=org_id)
