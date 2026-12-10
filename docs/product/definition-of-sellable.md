# Definition of Sellable — AgentKit Console (P2 Local Mode)

Every item needs test/runtime evidence before it can be checked off.

- [x] `CONSOLE-001`: Multi-repo read-only SQLite (`?mode=ro`) + JSONL/Markdown reader handles repos with and without `.agentkit/state.db` without mutating files (`tests/test_console.py`).
- [x] `CONSOLE-002`: `agentkit-console --repos ... --port ...` CLI launches FastAPI GET-only API (`200 /api/overview`, `/api/tasks`, `/api/events`, `/api/scorecard`, `/api/mistakes`, `/api/discussion`).
- [x] `CONSOLE-003`: Web UI renders CEO Portfolio (repos, Sellable %, task queue), CTO Quality Scorecard (role/model matrix, attribution %, mistakes, guardrail blocks, owner overrides), Activity Feed (hook noise hidden by default + toggle), and Task/Discussion drilldown (browser verified on `http://127.0.0.1:8765`).
- [x] `CONSOLE-004`: Automated `pytest` suite passes (`4 passed in 0.18s`: `mode=ro`, multi-repo merge, hook noise toggle, path traversal block, `owner.name` regression, no mutation routes) AND live multi-repo browser check passes against `/Users/ravi/Projects/ett_gns`, `/Users/ravi/Projects/agentkit`, and `/Users/ravi/Projects/agentkit-console`.
