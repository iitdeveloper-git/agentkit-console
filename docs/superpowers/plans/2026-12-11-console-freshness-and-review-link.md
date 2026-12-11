# Git Data Age and Honest PR Buttons Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show how old each repo's git data is, and only offer **Review** when a specific PR is recorded.

**Architecture:** `reader.py` computes three values (`last_fetch_at`, `pr_url`, `pr_search_url`) and passes them through the existing GET API. `static/app.js` renders them.

**Tech Stack:** Python 3.11+, FastAPI, pytest, plain JavaScript.

**Spec:** `docs/superpowers/specs/2026-12-11-console-freshness-and-review-link-design.md`

## Global Constraints

- Read-only: no `git fetch`, no GitHub calls, no writes to a watched repo.
- GET routes only.
- Button labels exactly **Review** (drawer: **Review on GitHub**) and **Find PR**.
- No warning colour or threshold for data age.
- Tooltip text: "Merges after the last fetch are not shown. Run git fetch in this repo."
- Work on branch `feat/data-age-and-pr-buttons`.

## Review Focus

- A failed `git fetch` empties `FETCH_HEAD` and updates its time: it must not read as a fresh fetch (Task 1).
- A registered path that is not a git repo: `null`, no crash (Task 1).
- A task file links one PR and the discussion mentions another: the full link wins (Task 2, existing behaviour).
- Clock skew giving a future fetch time: the age shows `1m`, never negative (`_format_age` already clamps).
- A fetch of some other branch counts as a fetch: documented limit in the spec, no test.

---

### Task 1: `last_fetch_at`

**Files:**
- Modify: `src/agentkit_console/reader.py`
- Test: `tests/test_console.py`

**Interfaces:**
- Produces: `_last_fetch_at(repo_path: Path) -> str | None` (ISO-8601 UTC). Repo summaries gain `last_fetch_at`. Attention items of kind `waiting-owner` / `waiting-review` gain `last_fetch_at` and `data_age_label: str | None` (from `_format_age`). Repo summaries also gain `data_age_label`.

- [ ] **Step 1: Write the failing tests**

```python
def _git_init(repo: Path) -> None:
    import subprocess
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)


def test_last_fetch_at_ignores_empty_and_takes_newest_worktree(tmp_path: Path) -> None:
    repo = tmp_path / "r"
    _git_init(repo)
    assert _last_fetch_at(repo) is None

    main = repo / ".git" / "FETCH_HEAD"
    main.write_text("")                       # what a failed fetch leaves behind
    assert _last_fetch_at(repo) is None

    main.write_text("abc\n")
    os.utime(main, (1_000_000, 1_000_000))
    wt = repo / ".git" / "worktrees" / "t1" / "FETCH_HEAD"
    wt.parent.mkdir(parents=True)
    wt.write_text("abc\n")
    os.utime(wt, (2_000_000, 2_000_000))
    assert _last_fetch_at(repo).startswith("1970-01-24")


def test_last_fetch_at_without_git_is_none(tmp_path: Path) -> None:
    assert _last_fetch_at(tmp_path) is None


def test_overview_carries_data_age(tmp_path: Path) -> None:
    repo = tmp_path / "r"
    _git_init(repo)
    (repo / "tasks" / "waiting-owner").mkdir(parents=True)
    (repo / "tasks" / "waiting-owner" / "TASK-5.md").write_text("# TASK-5: x\n", encoding="utf-8")
    (repo / ".git" / "FETCH_HEAD").write_text("abc\n")

    ov = TestClient(create_app([repo])).get("/api/overview").json()
    assert ov["repos"][0]["data_age_label"] == "1m"
    item = next(a for a in ov["attention"] if a.get("task_id") == "TASK-5")
    assert item["data_age_label"] == "1m"
    assert item["last_fetch_at"] == ov["repos"][0]["last_fetch_at"]
```

Add `_last_fetch_at` to the existing `agentkit_console.reader` import.

- [ ] **Step 2:** `pytest -q` → FAIL, `cannot import name '_last_fetch_at'`.
- [ ] **Step 3: Implement.** Get the common directory with `git -C <repo> rev-parse --git-common-dir` (resolve a relative result against `repo_path`; non-zero exit or `OSError` gives `None`). Take the newest mtime of the non-empty files among `<common>/FETCH_HEAD` and `<common>/worktrees/*/FETCH_HEAD`. Set both fields in `read_repo_snapshot`, and copy them onto the attention items by `repo_id`.
- [ ] **Step 4:** `pytest -q` → all pass.
- [ ] **Step 5:** Commit `feat(reader): report when each repo was last fetched`.

### Task 2: `pr_url` and `pr_search_url`

**Files:**
- Modify: `src/agentkit_console/reader.py` (`_read_tasks`, attention list)
- Test: `tests/test_console.py`

**Interfaces:**
- Produces: tasks and waiting attention items carry `pr_url: str` (recorded PR only) and `pr_search_url: str` (set only when `pr_url` is empty and the repo has a GitHub slug).

- [ ] **Step 1: Write the failing test**

```python
@pytest.mark.parametrize(("body", "remote", "pr_url", "search"), [
    ("see https://github.com/o/r/pull/7 and PR #9", True, "https://github.com/o/r/pull/7", ""),
    ("opened PR #9", True, "https://github.com/o/r/pull/9", ""),
    ("no record", True, "", "https://github.com/o/r/pulls?q=is%3Apr+TASK-5"),
    ("no record", False, "", ""),
])
def test_pr_links(tmp_path: Path, body: str, remote: bool, pr_url: str, search: str) -> None:
    import subprocess
    repo = tmp_path / "r"
    _git_init(repo)
    if remote:
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/o/r.git"], check=True)
    (repo / "tasks" / "waiting-owner").mkdir(parents=True)
    (repo / "tasks" / "waiting-owner" / "TASK-5.md").write_text(f"# TASK-5: x\n\n{body}\n", encoding="utf-8")

    client = TestClient(create_app([repo]))
    task = client.get("/api/tasks").json()["tasks"][0]
    assert (task["pr_url"], task["pr_search_url"]) == (pr_url, search)
    item = next(a for a in client.get("/api/overview").json()["attention"] if a.get("task_id") == "TASK-5")
    assert (item["pr_url"], item["pr_search_url"]) == (pr_url, search)
```

Add `import pytest`.

- [ ] **Step 2:** `pytest -q` → FAIL, `KeyError: 'pr_search_url'`.
- [ ] **Step 3: Implement** in `_read_tasks`: move the search fallback out of `pr_url` into `pr_search_url`; add the field to the task and attention dicts.
- [ ] **Step 4:** `pytest -q` → all pass.
- [ ] **Step 5:** Commit `feat(reader): separate recorded PR links from PR searches`.

### Task 3: UI

**Files:**
- Modify: `src/agentkit_console/static/app.js` (`renderOverview`, task board, `openTaskDrawer`, `renderProjects`)

**Interfaces:**
- Consumes: `pr_url`, `pr_search_url`, `data_age_label` from Tasks 1 and 2.

- [ ] **Step 1:** Add one helper, `prButton(item, reviewLabel = "Review")`, returning the **Review** link (`btn btn-xs btn-primary`) for `pr_url`, else **Find PR** (`btn btn-xs`) for `pr_search_url`, else `""`. Escape URLs with `esc` and keep `target="_blank" rel="noopener"` and `stopPropagation`. Use it in all three places; the board keeps its `waiting-owner` condition and the drawer passes `"Review on GitHub"`.
- [ ] **Step 2:** On waiting attention items and project cards show `git data <data_age_label> old`, or `fetch time unknown` when it is `null`, with the tooltip from Global Constraints.
- [ ] **Step 3:** `node --check src/agentkit_console/static/app.js` → exit 0. `pytest -q` → all pass.
- [ ] **Step 4: Browser check.** Run `PYTHONPATH=src python3 -m agentkit_console --repos /Users/ravi/Projects/ett_gns /Users/ravi/Projects/agentkit --port 8766`. On Overview, Tasks (including the drawer) and Projects, confirm the labels; TASK-019 shows **Find PR** and a data age. No console errors. Stop only this server.
- [ ] **Step 5:** Commit `feat(ui): show git data age and label PR searches`.
