# CONSOLE-001: Ship AgentKit Console P2 Local Mode (Read-Only SQLite UI)

- Repo: agentkit-console  - Risk: Medium
- Size: M                 - Status: done
- Owner agent: product-manager - Claimed by: Ravi Kant Yadav (2026-12-11T04:12:00+05:30)
- Sellable item: CONSOLE-001..CONSOLE-004
- Branch/worktree: main

## Expected outcome (locked once claimed)
A zero-setup local read-only multi-repo web console (`agentkit-console --repos ...`) opening `.agentkit/state.db` via `?mode=ro` and surfacing CEO Portfolio, CTO Scorecard, Mistakes/Blocks/Overrides, Activity timeline, and Task/Discussion inspection.

## Acceptance criteria
- [x] Strictly read-only SQLite (`?mode=ro`) and GET-only HTTP API
- [x] Falls back cleanly to JSONL/Markdown when `state.db` is absent
- [x] Hides noisy hook telemetry by default with toggle
- [x] Verified with pytest and headless browser against live `ett_gns` + `agentkit`

## Evidence
- Tests: `PYTHONPATH=src python3 -m pytest -v` (4 passed)
- Live UI: Verified at `http://127.0.0.1:8765` (0 console/network errors)
- Outcome result: met  - Outcome evidence: Multi-repo UI rendered `ett_gns`, `agentkit`, and `agentkit-console` live without mutating watched `.agentkit/state.db` files.
