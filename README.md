# AgentKit Console

Control plane for [AgentKit](https://github.com/iitdeveloper-git/agentkit)-governed repositories. It runs in one of two modes.

| | **Local mode** (`--repos`) | **Server mode** (`DATABASE_URL`) |
|---|---|---|
| Data | reads each repo's `.agentkit/state.db` (`?mode=ro`) and `logs/`, `tasks/` | PostgreSQL (or SQLite for dev), filled by agents via `POST /api/v1/ingest` |
| Auth | none (bind to 127.0.0.1) | IAM (OIDC) login, workspaces, roles |
| Writes | **none**, GET routes only | inbox, approvals, tokens, projects, members (admin only) |

## Server mode

- **Login and roles:** IAM (OIDC) sign-in. Each user gets a workspace. Workspace roles are `admin`, `member` and `readonly`. Every write route requires `admin`, except ingest tokens, which `member` may manage for themselves. `readonly` members can only view.
- **Ingest tokens:** per-repo, write-only (`akc_...`), stored hashed. Agents send events and mistakes with them, and poll the CEO Inbox. A token can never read Console data. A workspace can only mint tokens for its own projects.
- **CEO Inbox:** admins queue requirements in the UI. Agents claim them (`/api/v1/inbox/{id}/claim`) and report `in_progress`, `needs_info`, `rejected` or `done`. Admins can reply or requeue.
- **Approvals:** admins approve or request changes on waiting tasks, optionally merging the PR through the GitHub App. Every decision is audited.
- **Views:** Overview, Execution Flow, Live Agent Inspector, Tasks and Inbox, Quality scorecard, Mistakes, Activity.
- **Fails closed:** with a database configured, the Console refuses to start without `IAM_ISSUER`, `IAM_CLIENT_ID` and `SESSION_SECRET`. `AGENTKIT_ALLOW_NO_AUTH=1` overrides this for local development only.
- **Public routes:** `GET /api/health` returns only `{"status":"ok"}`. Ingest, inbox and webhook routes authenticate with a token or signature.

Configuration is in `.env.example`. Production runs as a container (`compose.prod.yaml`, Caddy config in `deploy/caddy/`). See the [deployment runbook](docs/deployment.md) for DeployKit CI/CD, secrets, tag releases, and rollback procedures.

## Optional HQ integration

Use the [HQ integration guide](docs/integrations/hq.md) for founder-only Jira/Tasks registration, verified sprint dispatch, company specialist telemetry and read-only schedule visibility. Disabled by default. Choose direct registration with scoped central connectors, or opt-in receiving-agent routing with each team member’s own authorized Jira/Sheets access; staged owner review is required.

## Local mode quickstart

```bash
pip install -e .
agentkit-console --repos /path/to/repo-a /path/to/repo-b --port 8765
```

Without installing: `PYTHONPATH=src python3 -m agentkit_console --repos /path/a /path/b --port 8765`, then open `http://127.0.0.1:8765`.

Local mode never writes to a watched repository.

## Development

```bash
pip install -e '.[dev]'
pytest -q
cd frontend && npm ci && npm run build   # outputs to src/agentkit_console/static/dist
```
