# Deployment Runbook (Production — DeployKit `@v1`)

`agentkit-console` Production deployments use reusable workflows from [`iitdeveloper-git/deploykit@v1`](https://github.com/iitdeveloper-git/deploykit) via [`.github/workflows/deploy-prod.yml`](../.github/workflows/deploy-prod.yml) and [`compose.prod.yaml`](../compose.prod.yaml).

> **Scope note:** This runbook covers Production only. An isolated UAT/RC stack (`deploy-uat.yml`, `v*-rc*`, separate UAT directory/DB/domain) and staging rollback drill are deferred to a follow-up ticket.

## Production Topology

| Component | Value |
|---|---|
| Host / SSH user | `<VPS_HOST>` / `<DEPLOY_USER>` (in `docker` group; note `docker` group grants root-equivalent access) |
| Directory | `/opt/agentkit-console` (contains `compose.prod.yaml` and `.env`) |
| Container / Compose service | `agentkit-console` |
| Image | `ghcr.io/iitdeveloper-git/agentkit-console:${IMAGE_TAG:?IMAGE_TAG must be set}` (includes `.[server,hq]`, runs as non-root `appuser` `10001:10001`) |
| Google SA mount | Single file `${HQ_GOOGLE_CREDENTIALS_FILE}` → `/run/secrets/hq-sheets-sa.json` (`read_only: true`, `create_host_path: false`) |
| Port binding | `127.0.0.1:3045:3045` |
| Docker networks | `iitd_data_network`, `iitd_edge_network` (both external) |
| Reverse proxy | Caddy site config (`deploy/caddy/agentkit-console.caddy`) |
| Database | PostgreSQL database `agentkit_console` on `core_postgres` |
| Health endpoint | `https://agentkit.iitdeveloper.com/api/health` (`200 {"status":"ok"}`) |

## DeployKit Workflows Reused (`@v1`)

- `iitdeveloper-git/deploykit/.github/workflows/docker-build.yml@v1` — builds `Dockerfile` (`linux/amd64`) and pushes `:<tag>` + `:latest` to GHCR. *(Note: `:latest` moves at build time, so it can point to a build whose deploy later failed; always deploy and roll back by explicit `vX.Y.Z` tag.)*
- `iitdeveloper-git/deploykit/.github/workflows/deploy-ssh-docker.yml@v1` — declares `environment: name: ${{ inputs.environment }}` (`Production`), uses strict `known_hosts` SSH, runs `docker compose pull` + `up -d --remove-orphans`, polls `/api/health`, and performs exact-image service-scoped rollback (`deploykit-rollback:agentkit-console`).
- `iitdeveloper-git/deploykit/.github/workflows/notify.yml@v1` — Telegram status alerts (`fail-on-error: false`).

## Triggers, Inputs & Approval Gates

| Trigger | Behavior |
|---|---|
| Push tag `vX.Y.Z` (excludes `-*` and `*rc*`) | Runs `authorize` → `resolve-source` → `test` → `build-and-push` → `deploy` → `notify`. |
| Push / merge to `main` | Runs CI only (`ci.yml`); **never deploys Production**. |
| `workflow_dispatch` | Inputs: `release_tag` (required, strict `vX.Y.Z`), `skip_build` (boolean, default `false` — redeploys/rolls back an existing GHCR tag without rebuilding or moving `:latest`). |

Safeguards enforced by `deploy-prod.yml`:
- `authorize` requires `github.actor` and `github.triggering_actor` to be `ravikant1918`.
- `resolve-source` validates `^v[0-9]+\.[0-9]+\.[0-9]+$`, verifies the dispatch tag matches `github.sha` (when `skip_build != true`), and verifies `git merge-base --is-ancestor "$GITHUB_SHA" origin/main` (when `skip_build != true`).
- `test` runs backend `pytest -q` (Python 3.13, `.[dev]`) and frontend `npm ci && npm run test:hq` (Node 22; Vite build + headless JSDOM smoke test — no browser required).
- Concurrency group `agentkit-console-production-deployment` (`cancel-in-progress: false`) serializes rollouts without cancelling mid-flight deploys.
- `deploy` uses `!cancelled()` and still requires `resolve-source == 'success'` plus either `skip_build == 'true'` or both `test == 'success'` and `build-and-push == 'success'`.
- Checkouts in `resolve-source` and `test` set `persist-credentials: false`.

### Security Boundary & Residual Risk

- `deploy-ssh-docker.yml@v1` marks `DEPLOY_*` as `required: true` on `workflow_call`, so those secrets must live at **repository or organization scope** (environment-only secrets evaluate empty when mapped explicitly on the caller side).
- Because of that, `Production` environment reviewers protect tagged runs entering `deploy-ssh-docker.yml@v1`'s `environment: Production` job, and `CODEOWNERS` protects merges into protected branches — **neither prevents a collaborator with direct repo write access from pushing a branch whose workflow reads repo/org secrets**.
- Mitigations: restrict write access to trusted owners only, configure a GitHub **tag ruleset** restricting `v*` creation to the owner, configure the `Production` environment with required reviewers + deployment tag rule `v*`, and add `CODEOWNERS` for `.github/workflows/`.

## Required GitHub Secrets

Configure at **repository or organization scope** (see security boundary note above):

| Secret | Required | Value / Notes |
|---|---|---|
| `DEPLOY_HOST` | Yes | Production VPS hostname or IP (`<VPS_HOST>`) |
| `DEPLOY_USER` | Yes | SSH deploy user (`<DEPLOY_USER>`) |
| `DEPLOY_SSH_KEY` | Yes | Private SSH key for `<DEPLOY_USER>` |
| `DEPLOY_SSH_KNOWN_HOSTS` | Yes | Host key entry from `ssh-keyscan -H -p <DEPLOY_PORT> <VPS_HOST>` (omit `-p` for port `22`) — **verify the fingerprint out-of-band** (provider console or existing trusted SSH session) before saving |
| `DEPLOY_PORT` | No | SSH port (defaults to `22`) |
| `REGISTRY_USERNAME` | No | Only if GHCR package stays private (paired with `read:packages` PAT) |
| `REGISTRY_PASSWORD` | No | `read:packages` PAT if GHCR package stays private (leave empty if Public) |
| `TELEGRAM_BOT_TOKEN` | No | Telegram bot token for `notify.yml@v1` |
| `TELEGRAM_CHAT_ID` | No | Telegram chat/group ID for `notify.yml@v1` |

## One-Time VPS Migration Steps (Strict Order Before First Deploy)

`deploy-ssh-docker.yml@v1` does **not** copy `compose.prod.yaml` to the VPS, and its rollback command (`deploy-ssh-docker.yml` line 251) opens a separate SSH session that does **not** re-export `IMAGE_TAG`. Complete steps 1–4 **before** approving the first `deploy` job:

1. Merge this PR after verified owner review (`AGENTS.md` enforcement path).
2. Configure the secrets above, the `Production` GitHub Environment (`required reviewers` + tag rule `v*`), a `v*` tag-creation ruleset, and `CODEOWNERS` for `.github/workflows/`.
3. **Pre-sync VPS config (before tagging):** copy the new `compose.prod.yaml` to `/opt/agentkit-console/compose.prod.yaml` (preserving existing `/opt/agentkit-console/.env`), and add a fail-closed placeholder in `/opt/agentkit-console/.env`:
   ```bash
   # Allows DeployKit rollback (separate SSH session, line 251) and manual
   # `docker compose ps/logs` to parse compose.prod.yaml, while still failing
   # closed if someone runs `docker compose up -d` without an explicit IMAGE_TAG.
   # Normal DeployKit deploys override this via shell `export IMAGE_TAG=...`.
   IMAGE_TAG=UNSET_USE_EXPLICIT_TAG
   # Absolute path to the single dedicated Google service-account JSON file (never a directory).
   # Permissions: parent dir owned by root:root (mode 0700); file owned by 10001:10001 (mode 0400)
   # so unprivileged host users (including ubuntu UID 1000) cannot read it directly.
   # Note: host users in the docker group remain root-equivalent and can still access it deliberately.
   HQ_GOOGLE_CREDENTIALS_FILE=/opt/agentkit-console/secrets/hq-sheets-sa.json
   ```
   - **Order matters:** place the JSON file and add `HQ_GOOGLE_CREDENTIALS_FILE` to `.env` **before** copying the new `compose.prod.yaml` (every `docker compose` command fails without it).
   - The container mounts only that single file read-only at `/run/secrets/hq-sheets-sa.json` and sets `GOOGLE_APPLICATION_CREDENTIALS` accordingly.
   - **Preflight (after `build-and-push` makes `<tag>` pullable, before approving `deploy`):** `IMAGE_TAG=<tag> docker compose -f compose.prod.yaml run --rm --no-deps agentkit-console sh -c 'test -f "$GOOGLE_APPLICATION_CREDENTIALS" && test -r "$GOOGLE_APPLICATION_CREDENTIALS"'` (prints no contents).
   - **Key rotation:** after an atomic replace of the JSON file, run `up -d --force-recreate` so the container picks up the new inode.
   - **Rollback UID note:** images older than the `10001:10001` pin cannot read a `10001:10001 0400` file (harmless only for pre-HQ images that do not read `GOOGLE_APPLICATION_CREDENTIALS`).
   - **Upstream follow-up:** update `iitdeveloper-git/deploykit` so `deploy-ssh-docker.yml` line 251 exports `IMAGE_TAG` during rollback.
4. **GHCR pull authentication (before `deploy` runs):**
   - **Recommended for private package:** set `REGISTRY_USERNAME` + `REGISTRY_PASSWORD` (`read:packages` PAT) before tagging.
   - **Alternative for public package:** push the first release tag, let `build-and-push` finish while **holding the `Production` reviewer approval**, switch `ghcr.io/iitdeveloper-git/agentkit-console` visibility to **Public** in GitHub Packages, and only then approve `deploy`.
5. Keep `/opt/agentkit-console/compose.prod.yaml` in sync whenever `compose.prod.yaml` changes in git.

## Release Procedure

1. Confirm `main` is green (`ci.yml` passing) and PRs are owner-reviewed.
2. Confirm one-time VPS migration steps 1–3 are complete, plus step 4 unless using the public-package option (and take a `pg_dump` backup of `agentkit_console` if the release includes schema changes). Check `docker image inspect agentkit-console:pre-9914bf7` on the VPS so the baseline rollback tag exists before the first GHCR rollout.
3. Cut and push an annotated SemVer tag from `main` (only after explicit founder approval):
   ```bash
   git checkout main && git pull origin main
   git tag -a v0.3.1 -m "Release v0.3.1"
   git push origin v0.3.1
   ```
4. Approve the `Production` environment gate in GitHub Actions (on the first release with a public package, set GHCR visibility to Public before approving).
5. Verify post-deploy:
   ```bash
   curl -fsS https://agentkit.iitdeveloper.com/api/health
   curl -sSI https://agentkit.iitdeveloper.com/ | head -n 5   # expects 302 -> /auth/login
   ```
   Confirm the Telegram notification and check `docker ps` / `docker logs --tail 20 agentkit-console` on the VPS.

## Rollback Procedure

> **Database hazard:** None of the container rollback paths below revert PostgreSQL schema or data changes. Keep migrations backward-compatible (additive / idempotent) or restore from a pre-release `pg_dump` backup if a schema change must be undone.

- **Automatic rollback (failed health check):** `deploy-ssh-docker.yml@v1` writes a temporary Compose override pinning `image: deploykit-rollback:agentkit-console`, restarts the service, re-checks `/api/health`, and removes the override. *(Relies on the `IMAGE_TAG` entry in `/opt/agentkit-console/.env` so Compose parses `compose.prod.yaml`.)*
- **Manual rollback to an earlier GHCR tag (second release onward):** Because the `Production` environment restricts deployments to `v*` tags, trigger **Actions → Deploy Production → Run workflow** with:
  - **Use workflow from:** an existing `v*` tag that includes `deploy-prod.yml` (e.g. the currently deployed tag `v0.3.2`, not `main`)
  - `release_tag`: previous GHCR-published tag (e.g. `v0.3.1`)
  - `skip_build`: `true` (leaves `:latest` untouched and skips rebuilding)
  - *Note:* The first GHCR release (`v0.3.1`) has no prior GHCR image — use the local baseline rollback below if rolling back `v0.3.1`.
- **Emergency VPS rollback to pre-GHCR baseline (`agentkit-console:pre-9914bf7`):**
  ```bash
  cd /opt/agentkit-console
  cat <<'EOF' > /tmp/agentkit-rollback.yaml
  services:
    agentkit-console:
      image: agentkit-console:pre-9914bf7
  EOF
  docker compose -f compose.prod.yaml -f /tmp/agentkit-rollback.yaml up -d agentkit-console
  rm -f /tmp/agentkit-rollback.yaml
  curl -fsS https://agentkit.iitdeveloper.com/api/health
  ```
  *(Note: `agentkit-console:pre-9914bf7` exists only on the VPS — `docker image prune -a` would delete it.)*
