# AgentKit Console — Phase 0 Assessment & Phase 2 Plan

## Phase 0 Assessment
- **Project:** Standalone P2 local companion UI (`agentkit-console`) for monitoring multiple AgentKit-governed repositories side-by-side.
- **Stack:** Python 3.13 + stdlib `sqlite3` (`?mode=ro` URI reader) + FastAPI + Uvicorn + zero-build static HTML/JS/CSS console.
- **Database Policy:** **SQLite read-only (`?mode=ro`) + local JSONL/Markdown fallback only in P2.** Postgres multi-developer ingest server arrives later in P3.
- **Profile & Autonomy:** `standard` profile (`Level C` cap; verify target = `pytest` suite + headless browser screenshot check).

| Capability | State | Decision | Impact |
|---|---|---|---|
| Git + worktrees | Present | Keep | Enables task isolation |
| Unit + API tests (`pytest`) | Build in P2 | Build | Gates merges at Level C |
| SQLite `mode=ro` reader | Build in P2 | Build | Zero writes to watched repos |
| Remote Postgres / IAM ingest | Absent in P2 | Later (P3) | Local mode stays zero-setup |

## ADR-001: Read-Only SQLite (`?mode=ro`) + JSONL Merge
- Open `.agentkit/state.db` exclusively with `file:<abs_path>?mode=ro` (`uri=True`) so watched repos suffer zero write-lock contention.
- Read `logs/events.jsonl` and `logs/mistakes.jsonl` when `state.db` is missing or behind WAL flush, deduplicating by `event_id` / `mistake_id`.
- Expose **GET-only** API routes in P2 (no approve/reject mutation surface until P4 IAM auth + audit).

## P2 Backlog (`Definition of Sellable` milestones)
- `CONSOLE-001`: Read-only SQLite + JSONL/Markdown multi-repo loader (`reader.py`)
- `CONSOLE-002`: Read-only FastAPI endpoints + `agentkit-console` CLI (`app.py`, `cli.py`)
- `CONSOLE-003`: Responsive CEO Portfolio, CTO Scorecard, Activity (with hook-noise toggle), and Task+Discussion drawer UI (`static/`)
- `CONSOLE-004`: Unit/API security & `mode=ro` test suite + live multi-repo Playwright UI check
