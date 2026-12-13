# AGENTS.md — AgentKit Governance Rules for agentkit-console

1. **Read-Only Contract for watched repos:** Never write to a watched repository's `.agentkit/state.db`, `logs/`, or `tasks/`. Open them exclusively via `?mode=ro` (local mode). Server mode writes only to the Console's own database, and every write route must enforce `_require_admin()` (or a documented per-user rule for ingest tokens).
2. **Fail closed:** server mode must refuse to start without IAM and `SESSION_SECRET`; public routes (`/api/health`, `/auth/*`, `/static/*`) must never return tenant data; a workspace must never touch another workspace's projects or tokens.
3. **No Secrets / Pre-Outbox Redaction:** Never read, print, or persist `.env` files, API keys, or tokens.
4. **Never Discard Uncommitted Work:** Always inspect `git status` and preserve uncommitted edits cleanly in isolated worktrees.
5. **Never Skip Review (`tasks/waiting-review/`):** Every change requires passing tests (`pytest -q`) and `claude -p` adversarial review (if quota is exhausted, wait in `tasks/waiting-review/`).
6. **Enforcement Paths:** `scripts/agents/`, `.github/workflows/`, `AGENTS.md`, and `ecosystem.yaml` are High-risk and must only land via verified owner review.
