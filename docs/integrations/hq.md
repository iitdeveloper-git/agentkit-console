# Opt-in HQ Console integration

The Console remains the engineering control room. HQ's existing Jira issue and matching Tasks row are the sources of work authority. Standalone installations and other workspaces retain their existing behavior.

## Configuration and authorization

This is intentionally **disabled** unless `HQ_WORKSPACE_ID` is configured. IAM is mandatory. The configured founder must be a Console admin; other admins cannot register, requeue, reply to, or approve HQ tasks. The connector account must have scoped Jira permission for the configured project and board (issue create, assign, sprint placement, read and issue property update) and edit access only to the intended Sheets workbook. Never put tokens, workspace IDs, client information or private URLs in a repository. Use deployment secret storage and service-account/application-default Google credentials (optional `.[hq]` dependency); a short-lived test bearer token can also be supplied.

See commented settings in `.env.example`. All IAM and alert addresses there are illustrative placeholders; supply approved values through deployment configuration. Existing runtime environment values are not changed by updating the example. The allowed human owner names and Jira account IDs come from an operator-reviewed JSON mapping; all sprint options come from the actual configured Jira board. The sheet header names and accepted values match the Tasks template; adjust the configured last column and maximum row to the existing data grid. The implementation only writes named input cells within an existing blank formula-provisioned row, using RAW values, never inserts rows or overwrites calculated fields. Existing rows with the same Jira key are reused. This intentionally extends the old Console-only write boundary **only** for the two explicitly configured HQ records; owner review of this architecture change is required before deployment.

## Intake and dispatch

1. Founder supplies a request with a stable browser request ID, an authorized owner, project, priority and backlog/current/future placement and explicitly confirms internal reversible work only. The Console persists an unclaimable pending item before calling external APIs.
2. A workspace-scoped database lease serializes registration. Jira issue creation uses a stable external marker label; every external write is checkpointed first. A repeated request ID returns/reconciles the same Console item, not a second task. A failed response after an external mutation is uncertain: reconcile the existing stable Jira label or matching Tasks Jira link before retry. Never blindly repeat an unresolved write. If no match exists after a previous attempted write, leave blocked for owner reconciliation.
3. Verify Jira project, assigned owner and sprint membership, and matching Tasks row. Backlog/future items remain parked. A founder retry on a future item whose selected sprint has actually become active can promote the existing request; it does not create a second task. An item parked in backlog needs explicit reassignment through the normal HQ planning process before dispatch; there is no automatic sprint assignment.
4. Current-sprint dispatch requires a registered Jira/Sheet pair, permitted owner, Jira not done, actual sprint membership and active state, matching Monday date, a Ready/Under way Tasks formula, and explicit no restricted-action approval on the registered internal task. Missing, unavailable, inconsistent, duplicate or stale records are blocked. Queue reads and atomic claim re-verify eligibility. Registered items are blocked if HQ configuration is removed. Claimed state and progress are scoped to the authenticated claim owner.
5. The existing AgentKit opt-in client must also require the server's fresh registration fields on queue/claim/resume: `hq_registration = {jira_key, task_id, placement, sprint_id, registration_status, dispatch_allowed}`. No background watcher is enabled by this change.
6. Agent status reports write minimal, idempotent execution metadata to the verified Jira issue property (`agentkit-console`) and a labeled status line in the matching Tasks Notes cell, preserving other notes. **No automatic Jira or Tasks Done/quality/evidence acceptance**. The founder and existing review procedure determine delivery completion. Feedback failures appear in the inbox item and are retried on a subsequent authorized status event. Never submit raw agent notes/logs to the HQ tracker.
7. Founder-only Console approvals remain distinct from HQ delivery approval. The HQ Console may record approval/review but cannot merge PRs automatically. Production deployment, spending, external publishing and other restricted actions require their own policies and approvals.

## Monitoring

HQ & Schedules shows five configured company specialist profiles, separate from engineering AgentKit processes. Only telemetry tagged `hq:<profile-id>` from the explicitly authorized telemetry repository is considered observed. Recent observation is not a running process guarantee; stale and unknown are explicit. No new agent process is created by this view. Only team-safe schedule names and metadata should be supplied by the source. HQ registration/status changes do not trigger the legacy Sendrin notifications; separately authorized notification routing remains in HQ. A scoped schedule metadata HTTPS endpoint may return `{"items":[{"id":"...","name":"...","source":"...","state":"...","next_run":"...","last_run":"...","last_result":"..."}]}`; no endpoint or failure means unavailable, not fabricated zero/success. This endpoint is optional and no automation creation, cancellation or state mutation is performed. Current ChatGPT Dot schedule access requires an authorized source adapter; it is not automatically available to Console.

## Safe rollout and limits

- Test with a staging Jira project/board and a copied workbook using a fresh reduced-scope connector account. Validate all field names, owner/sprint permission, conditional formulas, status values, and rollback steps. Do not use real task data in test logs.
- **Google Sheets has no conditional compare-and-swap for values.** The Console serializes registrations from its own processes, re-reads the exact free row immediately before writing, and verifies uniqueness after write. To avoid overwriting concurrent manual edits, allocate a Console-controlled input range or otherwise coordinate a single registration writer during a controlled pilot; do not run concurrent manual allocation in that range. Do not enable if exclusive allocation is not agreed.
- Unknown write outcome without a matching stable record requires owner reconciliation; there is no speculative second issue or row. This favors no duplicates and no unsafe dispatch over automatic availability.
- Do not enable scheduled watcher, production rollout or public publishing until repository owner review and staging tests pass. If rollback is needed, disable new HQ intake and stop AgentKit HQ mode/watchers under owner control; existing certified HQ records should be reconciled, not deleted. Previously registered HQ inbox items remain blocked when the connector is disabled.
- This connector registers/resolves existing configured HQ records; it does not create a new tracker or overwrite the established approval register.

Tests: backend synthetic mocked Jira/Sheets, claim/ownership, current/future/backlog, ambiguous writes, permission failures, preserved formula fields, external metadata feedback, and standalone regression suite. Run `pytest -q` and `cd frontend && npm ci && npm run test:hq`. The latter executes the built React UI with JSDOM and synthetic API data; real-browser layout and live credential permission smoke remain deployment gates.

## Receiving-agent registration (opt-in)

Set `HQ_REGISTRATION_MODE=agent` with `HQ_WORKSPACE_ID`, `HQ_FOUNDER_EMAIL` and
`HQ_AGENT_OWNERS_JSON={"Example Name":"member@example.test"}`. The mapping key is
the exact HQ Tasks owner label; value is the authenticated Console token developer
identity. This is an alternative to direct mode, not a fallback. The Console
application needs **no central Jira or Google Sheets credential** in this mode.
The direct-mode deployment template may still require a Google service-account
mount; the deployment maintainer must make that mount optional and review the
configuration before activating agent mode. Do not deploy with dummy credentials.

The founder creates an internal-only request with a stable request ID and assigned
owner. For current sprint the receiving AI resolves the active sprint; for future
sprint the founder supplies a numeric Jira sprint ID. Backlog has no sprint ID.
The Console stores `needs_info` as registration-only pending, never a legacy queue
entry. A registration lease is scoped to workspace, repository, assigned developer,
and the exact ingest token; it expires shortly before a 30-minute durable workspace writer lock. Only one routed registration may write the shared Tasks register at a time. Stop writes before lease expiry; if timed out or partially written, reconcile by durable ID before further writes. A founder retry is allowed
after a failed/blocked report or expired lease; the request ID remains stable.
The receiving agent must use a locally configured trusted Jira/Sheets adapter that
finds the durable request marker before writing, reconciles both records on retry,
does not duplicate existing Jira issues or Tasks rows, and validates the actual
owner, placement, current sprint and Ready/internal approval status. The receiver
must revalidate against its own authorized Jira/Sheets connectors before each job,
resume or continuation. Missing access or uncertain writes means stop and report
failure, not execution. Console records authenticated receiving-agent evidence,
**not independent server verification**. It never closes Jira, marks Tasks accepted,
or issues founder approval based on a report.

### Agent protocol (v1)

Only compatible workers send `X-HQ-Capability: agent-registration-v1` together
with their existing scoped ingest bearer authorization. Legacy clients receive
no routed work and cannot claim or update it, regardless of mode changes.

- `GET /api/v1/inbox/registration` returns assigned pending requests
  (`items`), using the same top-level title, requirement, priority and repo fields
  as the inbox. `hq_registration` includes `registration_mode`, stable
  `request_id` (equal to `inbox_id`), owner, assigned developer, requested
  placement and sprint. No credential or lease secret appears in lists.
- `POST /api/v1/inbox/{id}/registration/claim` returns `item` and opaque
  `lease_id`. No actual work is authorized by this lease.
- `POST /api/v1/inbox/{id}/registration/report` accepts
  `{lease_id,jira_key,task_id,placement,sprint_id,registration_status,ready,verified}`.
  IDs and proposed placement must match the request, registered reports require
  a verified Jira/Tasks pair, and failed reports can omit IDs. Both booleans
  are literal JSON booleans. No arbitrary credential, URL, log or note belongs
  in this report. The response identifies the receiving agent as evidence source.
- `GET /api/v1/inbox?status=queued` is only a compatible view of recorded,
  unclaimed, current-sprint, agent-reported Ready items; compatible
  `POST /api/v1/inbox/{id}/claim` atomically claims one. It is still mandatory
  for the worker to independently read its authorized Jira and Tasks data
  before actual work. Backlog, future, failed, incomplete, legacy or mismatched
  requests cannot dispatch. A future/backlog request is not automatically
  promoted; a founder must make an explicit planning decision outside dispatch.
- `GET /api/v1/inbox?status=in_progress` and existing status reporting are
  claimant-only and capability-gated. Progress reported to Console is not a
  substitute for the receiving AI updating HQ with its own access.
- Deployment and actual connected-account tests, independent adversarial review,
  and founder acceptance are separate prerequisites; synthetic tests do not
  verify live permissions or credentials.

### Registration reconciliation and operations

A failed receipt may report already observed Jira or Tasks IDs as partial
evidence, but may not assert verification or readiness. Those identities stay
reserved to the request across retries, including failures that omit them.
The same authenticated token may replay its last identical accepted receipt
without another write; a founder retry invalidates the old receipt lease.
A conflicting identity requires founder reconciliation of the actual source
records; the ordinary retry does not reassign or release IDs. There is no
automatic reassignment or identity-reset operation.

The workspace lease coordinates Console-routed registrations only. Independent
interactive changes outside that flow must be coordinated separately with the
shared Tasks owner. The receiving agent must stop writes before the advertised
lease expiry and reconcile any uncertain partial write using the same durable
request ID. Deployment review must confirm the configured developer identities,
token administration and membership policies, appropriate founder-only controls,
and whether displayed owner/account identities are appropriate for the workspace
audience. Do not assume those operational controls have been live-tested.
