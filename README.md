# AgentKit Console (P2 Local Mode)

Read-only local companion UI for watching one or more [AgentKit](https://github.com/iitdeveloper-git/agentkit)-governed repositories side-by-side.

- **Zero external DB server (P2):** opens each repository's `.agentkit/state.db` in SQLite read-only mode (`?mode=ro`) with clean fallback to `logs/events.jsonl`, `logs/mistakes.jsonl`, `logs/discussions/*.md`, `tasks/*/*.md`, and `docs/product/definition-of-sellable.md`.
- **Read-only by design:** exposes `GET` routes only — no mutations, no remote approval buttons, and no writes to any watched repository.
- **Views:**
  - **CEO Portfolio:** cross-repo summary, Sellable progress %, active / waiting-owner / waiting-review queues, filterable task ledger.
  - **CTO Quality & Telemetry:** per-role / per-model scorecards, attribution health (% role & task attributed vs unassigned hooks), mistake ledger, guardrail blocks, and owner enforcement overrides.
  - **Activity & Discussions:** chronological event timeline (hook telemetry noise hidden by default with a toggle) plus task brief & `logs/discussions/<TASK-ID>.md` drilldown drawer.

## Quickstart

```bash
pip install -e .
agentkit-console --repos /path/to/repo-a /path/to/repo-b --port 8765
```

Or without installing:

```bash
PYTHONPATH=src python3 -m agentkit_console --repos /Users/ravi/Projects/ett_gns /Users/ravi/Projects/agentkit --port 8765
```

Then open `http://127.0.0.1:8765`.
