const state = {
  repo: "",
  activeTab: "ceo",
  showHooks: false,
  overview: null,
  tasks: [],
  scorecard: null,
  mistakes: [],
  events: [],
};

const esc = (s) =>
  String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

function badgeClass(val) {
  const v = String(val || "").toLowerCase();
  if (["done", "approved", "met", "ok", "low"].includes(v)) return "badge-ok";
  if (["waiting-owner", "waiting-review", "review", "medium", "partial", "pending"].includes(v)) return "badge-warn";
  if (["high", "critical", "not_met", "blocked", "changes_requested"].includes(v)) return "badge-bad";
  return "badge-info";
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}

function renderKpis(ov) {
  const el = document.getElementById("kpiStrip");
  const cards = [
    ["Repos Watched", ov.repos_count, "SQLite mode=ro"],
    ["Action Events", ov.action_events, `${ov.hook_events} hook telemetry`],
    ["Open Tasks", ov.open_tasks, `${ov.done_tasks} done`],
    ["Waiting Owner", ov.waiting_owner_tasks, `${ov.waiting_review_tasks} waiting review`],
    ["Role Attribution", `${ov.role_attributed_pct}%`, `${ov.action_task_attributed_pct}% actions have task`],
    ["Mistakes / Blocks", `${ov.mistakes} / ${ov.guardrail_blocks}`, `${ov.enforcement_overrides} owner overrides`],
  ];
  el.innerHTML = cards
    .map(
      ([label, val, sub]) => `
      <div class="kpi-card">
        <div class="kpi-label">${esc(label)}</div>
        <div class="kpi-value">${esc(val)}</div>
        <div class="kpi-sub">${esc(sub)}</div>
      </div>`
    )
    .join("");
}

function renderRepos(repos) {
  const sel = document.getElementById("repoFilter");
  const cur = sel.value;
  sel.innerHTML = `<option value="">All Repos (${repos.length})</option>` +
    repos.map((r) => `<option value="${esc(r.repo_id)}">${esc(r.name)}</option>`).join("");
  if (cur && repos.some((r) => r.repo_id === cur)) sel.value = cur;

  const cards = document.getElementById("repoCards");
  const visible = state.repo ? repos.filter((r) => r.repo_id === state.repo) : repos;
  cards.innerHTML = visible
    .map((r) => {
      const q = r.queue_counts || {};
      const dbPill = r.has_state_db ? "state.db (mode=ro)" : "JSONL / Markdown only";
      return `
      <div class="repo-card">
        <div class="repo-card-top">
          <span class="repo-name">${esc(r.name)}</span>
          <span class="badge badge-info">profile: ${esc(r.profile)}</span>
        </div>
        <div class="repo-path mono">${esc(r.path)}</div>
        <div class="muted">Sellable progress: <b>${esc(r.sellable_pct)}%</b> (${esc(r.sellable_done)}/${esc(r.sellable_total)})</div>
        <div class="progress-bar"><div class="progress-fill" style="width:${Number(r.sellable_pct) || 0}%"></div></div>
        <div class="pill-row">
          <span class="pill">${esc(dbPill)}</span>
          <span class="pill">events: ${esc(r.total_events)}</span>
          <span class="pill">role attr: ${esc(r.role_attributed_pct)}%</span>
          <span class="pill">backlog: ${esc(q.backlog || 0)}</span>
          <span class="pill">in-progress: ${esc(q["in-progress"] || 0)}</span>
          <span class="pill">waiting-owner: ${esc(q["waiting-owner"] || 0)}</span>
          <span class="pill">done: ${esc(q.done || 0)}</span>
        </div>
      </div>`;
    })
    .join("");
}

function renderTasks() {
  const st = document.getElementById("taskStatusFilter").value;
  const rk = document.getElementById("taskRiskFilter").value;
  const q = document.getElementById("taskSearch").value.trim().toLowerCase();
  const rows = state.tasks.filter((t) => {
    if (st && t.status !== st) return false;
    if (rk && t.risk.toLowerCase() !== rk) return false;
    if (q) {
      const hay = `${t.task_id} ${t.title} ${t.owner_agent} ${t.claimed_by} ${t.repo}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const body = document.getElementById("tasksBody");
  if (!rows.length) {
    body.innerHTML = `<tr><td colspan="7" class="muted">No matching tasks found.</td></tr>`;
    return;
  }
  body.innerHTML = rows
    .map(
      (t, idx) => `
      <tr class="clickable" data-task-idx="${idx}">
        <td>${esc(t.repo)}</td>
        <td><b>${esc(t.task_id)}</b><div class="muted">${esc(t.title.replace(/^TASK-\S+\s*:?\s*/i, "").slice(0, 64))}</div></td>
        <td><span class="badge ${badgeClass(t.status)}">${esc(t.status)}</span></td>
        <td><span class="badge ${badgeClass(t.risk)}">${esc(t.risk)}</span></td>
        <td>${esc(t.owner_agent || "—")}<div class="muted">${esc(t.claimed_by)}</div></td>
        <td>${esc(t.expected_outcome || "—")}</td>
        <td><span class="badge ${badgeClass(t.outcome_result)}">${esc(t.outcome_result)}</span></td>
      </tr>`
    )
    .join("");

  body.querySelectorAll("tr[data-task-idx]").forEach((tr) => {
    tr.addEventListener("click", () => {
      const task = rows[Number(tr.dataset.taskIdx)];
      if (task) openTaskDrawer(task);
    });
  });
}

function renderCto(sc, mistakes) {
  const alertsEl = document.getElementById("alertsBanner");
  alertsEl.innerHTML = (sc.alerts || [])
    .map((a) => `<div class="alert-item">${esc(a.message)}</div>`)
    .join("");

  document.getElementById("attributionBadge").textContent =
    `Role attributed: ${sc.overview.role_attributed_pct}% | Action tasks: ${sc.overview.action_task_attributed_pct}%`;

  document.getElementById("scorecardBody").innerHTML =
    (sc.scorecard || [])
      .map(
        (r) => `
      <tr>
        <td><b>${esc(r.agent)}</b></td>
        <td class="mono">${esc(r.model)}</td>
        <td>${esc(r.events)}</td>
        <td>${esc(r.action_events)}</td>
        <td>${esc(r.approvals)}</td>
        <td>${esc(r.changes_requested)}</td>
        <td>${esc(r.guardrail_blocks)}</td>
        <td>${esc(r.mistakes)} (${esc(r.high_critical_mistakes)})</td>
        <td>${esc(r.tokens_recorded)}</td>
        <td>$${Number(r.cost_usd || 0).toFixed(4)}</td>
      </tr>`
      )
      .join("") || `<tr><td colspan="10" class="muted">No scorecard rows yet.</td></tr>`;

  document.getElementById("mistakesBody").innerHTML =
    mistakes
      .map(
        (m) => `
      <tr>
        <td class="mono">${esc(m.ts.slice(0, 19))}</td>
        <td>${esc(m.repo)}</td>
        <td><b>${esc(m.task_id)}</b></td>
        <td>${esc(m.agent)} <span class="muted">(${esc(m.model)})</span></td>
        <td><span class="badge badge-info">${esc(m.category)}</span></td>
        <td><span class="badge ${badgeClass(m.severity)}">${esc(m.severity)}</span></td>
        <td>${esc(m.caught_by)}</td>
        <td><div>${esc(m.description)}</div><div class="muted">Check: ${esc(m.check_added)}</div></td>
      </tr>`
      )
      .join("") || `<tr><td colspan="8" class="muted">Zero mistakes recorded.</td></tr>`;

  document.getElementById("blocksBody").innerHTML =
    (sc.guardrail_blocks || [])
      .slice(0, 50)
      .map((b) => `<tr><td class="mono">${esc(b.ts.slice(0, 19))}</td><td>${esc(b.repo)}</td><td>${esc(b.agent)}</td><td>${esc(b.summary)}</td></tr>`)
      .join("") || `<tr><td colspan="4" class="muted">No guardrail blocks.</td></tr>`;

  document.getElementById("overridesBody").innerHTML =
    (sc.enforcement_overrides || [])
      .slice(0, 50)
      .map((o) => `<tr><td class="mono">${esc(o.ts.slice(0, 19))}</td><td>${esc(o.repo)}</td><td>${esc(o.task_id)}</td><td>${esc(o.summary)}</td></tr>`)
      .join("") || `<tr><td colspan="4" class="muted">No owner overrides logged.</td></tr>`;
}

function renderActivity(repos, events) {
  const visibleRepos = state.repo ? repos.filter((r) => r.repo_id === state.repo) : repos;
  const chips = [];
  visibleRepos.forEach((r) => {
    (r.discussions || []).forEach((name) => {
      chips.push(
        `<button class="chip-btn" data-repo="${esc(r.repo_id)}" data-name="${esc(name)}">${esc(r.name)} / ${esc(name)}</button>`
      );
    });
  });
  const dl = document.getElementById("discussionsList");
  dl.innerHTML = chips.join("") || `<span class="muted">No discussion threads found.</span>`;
  dl.querySelectorAll(".chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => openDiscussionDrawer(btn.dataset.repo, btn.dataset.name));
  });

  document.getElementById("eventsBody").innerHTML =
    events
      .map(
        (e) => `
      <tr>
        <td class="mono">${esc(e.ts.slice(0, 19))}</td>
        <td>${esc(e.repo)}</td>
        <td>${esc(e.agent)} <span class="muted">(${esc(e.model || "—")})</span></td>
        <td><b>${esc(e.task_id)}</b></td>
        <td class="mono">${esc(e.event_type)}</td>
        <td>${esc(e.summary)}</td>
        <td><span class="badge ${badgeClass(e.result)}">${esc(e.result)}</span></td>
      </tr>`
      )
      .join("") || `<tr><td colspan="7" class="muted">No events match filter.</td></tr>`;
}

async function openTaskDrawer(task) {
  const dr = document.getElementById("drawer");
  document.getElementById("drawerTitle").textContent = `${task.repo} · ${task.task_id}`;
  document.getElementById("drawerMeta").textContent = `${task.status} · Risk: ${task.risk} · Claimed: ${task.claimed_by}`;
  let discHtml = `<p class="muted">No discussion file recorded yet.</p>`;
  if (task.has_discussion && task.discussion_name) {
    try {
      const d = await fetchJson(`/api/discussion?repo=${encodeURIComponent(task.repo_id)}&name=${encodeURIComponent(task.discussion_name)}`);
      discHtml = `<h4>Discussion (${esc(task.discussion_name)})</h4><pre>${esc(d.content)}</pre>`;
    } catch {
      discHtml = `<p class="muted">Unable to load discussion file.</p>`;
    }
  }
  document.getElementById("drawerBody").innerHTML = `
    <p><b>Expected outcome:</b> ${esc(task.expected_outcome || "—")}</p>
    <p><b>Outcome result:</b> <span class="badge ${badgeClass(task.outcome_result)}">${esc(task.outcome_result)}</span></p>
    <h4>Task Brief</h4>
    <pre>${esc(task.body)}</pre>
    ${discHtml}
  `;
  dr.classList.add("open");
  dr.setAttribute("aria-hidden", "false");
}

async function openDiscussionDrawer(repoId, name) {
  const dr = document.getElementById("drawer");
  document.getElementById("drawerTitle").textContent = `${repoId} · ${name}`;
  document.getElementById("drawerMeta").textContent = "logs/discussions thread";
  try {
    const d = await fetchJson(`/api/discussion?repo=${encodeURIComponent(repoId)}&name=${encodeURIComponent(name)}`);
    document.getElementById("drawerBody").innerHTML = `<pre>${esc(d.content)}</pre>`;
  } catch {
    document.getElementById("drawerBody").innerHTML = `<p class="muted">Failed to load discussion.</p>`;
  }
  dr.classList.add("open");
  dr.setAttribute("aria-hidden", "false");
}

async function refreshAll() {
  const rq = state.repo ? `?repo=${encodeURIComponent(state.repo)}` : "";
  const evQ = `?include_hooks=${state.showHooks ? "true" : "false"}${state.repo ? `&repo=${encodeURIComponent(state.repo)}` : ""}`;
  const [ov, tData, sc, mData, evData] = await Promise.all([
    fetchJson("/api/overview"),
    fetchJson(`/api/tasks${rq}`),
    fetchJson(`/api/scorecard${rq}`),
    fetchJson(`/api/mistakes${rq}`),
    fetchJson(`/api/events${evQ}`),
  ]);
  state.overview = ov;
  state.tasks = tData.tasks || [];
  state.scorecard = sc;
  state.mistakes = mData.mistakes || [];
  state.events = evData.events || [];

  renderKpis(state.repo ? sc.overview : ov.overview);
  renderRepos(ov.repos || []);
  renderTasks();
  renderCto(sc, state.mistakes);
  renderActivity(ov.repos || [], state.events);
  document.getElementById("lastUpdated").textContent = `Updated ${new Date().toLocaleTimeString()}`;
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    state.activeTab = btn.dataset.tab;
  });
});

document.getElementById("repoFilter").addEventListener("change", (e) => {
  state.repo = e.target.value;
  refreshAll().catch(console.error);
});
document.getElementById("taskStatusFilter").addEventListener("change", renderTasks);
document.getElementById("taskRiskFilter").addEventListener("change", renderTasks);
document.getElementById("taskSearch").addEventListener("input", renderTasks);
document.getElementById("showHooksToggle").addEventListener("change", (e) => {
  state.showHooks = e.target.checked;
  refreshAll().catch(console.error);
});
document.getElementById("refreshBtn").addEventListener("click", () => refreshAll().catch(console.error));
document.getElementById("drawerClose").addEventListener("click", () => {
  const dr = document.getElementById("drawer");
  dr.classList.remove("open");
  dr.setAttribute("aria-hidden", "true");
});

refreshAll().catch((err) => {
  document.getElementById("lastUpdated").textContent = `Error: ${err.message}`;
});
setInterval(() => {
  if (document.getElementById("autoRefresh").checked) {
    refreshAll().catch(console.error);
  }
}, 15000);
