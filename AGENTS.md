# AGENTS.md — AgentKit Governance Rules for agentkit-console

1. **Read-Only Contract (P2):** Never write to watched repository `.agentkit/state.db` files, `logs/`, or `tasks/`. Open SQLite exclusively via `?mode=ro` URI connections.
2. **No Secrets / Pre-Outbox Redaction:** Never read, print, or persist `.env` files, API keys, or tokens.
3. **Never Discard Uncommitted Work:** Always inspect `git status` and preserve uncommitted edits cleanly in isolated worktrees.
4. **Never Skip Review (`tasks/waiting-review/`):** Every change requires passing tests (`pytest -q`) and `claude -p` adversarial review (if quota is exhausted, wait in `tasks/waiting-review/`).
5. **Enforcement Paths:** `scripts/agents/`, `.github/workflows/`, `AGENTS.md`, and `ecosystem.yaml` are High-risk and must only land via verified owner review.
