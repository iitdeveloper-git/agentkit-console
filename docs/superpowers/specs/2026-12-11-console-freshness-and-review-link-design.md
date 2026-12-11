# Spec: git data age and honest PR buttons

Status: **approved by owner** (2026-12-11), then changed to approach A for PR buttons after owner feedback

## Why

Two things on the Overview page misled the owner:

1. Sendrin TASK-009 showed "waiting for you" after PR #73 had merged. The console reads only local git refs, and the local copy had not been fetched since before the merge.
2. TASK-019 showed a **Review** button, but it has no PR. The button opened an empty PR search.

## Goals

- The owner can see how old each repo's git data is, where a decision is being asked for.
- A button labelled **Review** always opens a specific PR.

## Non-goals

- The console does not run `git fetch`, call GitHub, or write anything to a watched repo (read-only contract, `AGENTS.md` rule 1).
- No change to how merged task IDs are detected.

## Design

### 1. Git data age

- `reader.py` adds `last_fetch_at` (ISO-8601 UTC, or `null`) to each repo summary: the newest modification time of `FETCH_HEAD` in the git common directory and in `worktrees/*/`. Worktrees keep their own `FETCH_HEAD`, and agents often fetch from them.
- Each waiting item in **Needs Attention** shows `git data 29m old`, or `fetch time unknown` when `last_fetch_at` is `null`. An empty `FETCH_HEAD` is ignored, because a failed fetch leaves one with a new time.
- Each card on **Projects** shows the same value.
- No warning colour or threshold. In the incident the data was only about 30 minutes old, so any sensible threshold would have missed it. The tooltip says: "Merges after the last fetch are not shown. Run git fetch in this repo."

Limit: this is the time of the last fetch, not proof that `dev` and `main` were included in it.

### 2. PR buttons

- `pr_url` is set only from a full PR link or `PR #<n>` in the task file or discussion. Otherwise it is empty.
- The task file is checked before the discussion; in each, a link to this repo wins over `PR #<n>`, which wins over a link to another repo.
- With `pr_url`: **Review**. Without it: no button.
- Applies to all three places that render `pr_url` in `static/app.js`: Needs Attention, the task board and the task drawer.
- Changed after owner feedback (2026-12-11): the first approved version showed **Find PR**, a PR search. For a task with no PR it opened an empty page, so approach A replaced B.

## Approaches

| For PR buttons | Trade-off |
|---|---|
| **A. Hide when no link is recorded (chosen)** | Simplest, but hides the way to real PRs such as #73 |
| **B. Review or Find PR** | Honest about what the console knows; TASK-019 still has a button that finds nothing, labelled as a search |
| **C. Ask GitHub** | Accurate, but needs network access and a token, and ends local-only mode |

| For data age | Trade-off |
|---|---|
| **Show the age (recommended)** | Read-only; the owner still has to fetch |
| **Console fetches** | Always current, but writes to watched repos and breaks the read-only contract |

## Tests

- `last_fetch_at`: no `FETCH_HEAD` or an empty one gives `null`; a newer one in a worktree wins.
- PR fields: recorded link, `PR #n`, no record (with and without a slug).
- Existing tests still pass; browser check of the three button places.

## Left to the builder

Wording of the age label beyond the examples, and where it sits on each card.
