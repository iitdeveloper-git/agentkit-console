const ROLE_META = {
  cto: { name: "CTO", icon: "brain-circuit" },
  "product-manager": { name: "Product Manager", icon: "compass" },
  manager: { name: "Eng Manager", icon: "clipboard-list" },
  architect: { name: "Architect", icon: "drafting-compass" },
  builder: { name: "Builder", icon: "hammer" },
  reviewer: { name: "Reviewer", icon: "search-check" },
  tester: { name: "Tester", icon: "flask-conical" },
  security: { name: "Security", icon: "shield-check" },
  "ui-ux-designer": { name: "UI/UX Designer", icon: "palette" },
  "docs-writer": { name: "Docs Writer", icon: "file-text" },
  deployer: { name: "Verifier", icon: "rocket" },
  verifier: { name: "Verifier", icon: "rocket" },
  orchestrator: { name: "Orchestrator", icon: "cpu" },
  "self-test": { name: "Self Test", icon: "check-circle-2" },
  "git-hook": { name: "Git Hook", icon: "git-branch" },
  "run-loop": { name: "Run Loop", icon: "repeat" },
  owner: { name: "Owner", icon: "crown" },
  unclaimed: { name: "Unclaimed (Backlog)", icon: "inbox" },
  unknown: { name: "Unattributed", icon: "help-circle" },
};

const state = {
  repo: "",
  roleFilter: "",
  statusFilter: "",
  stageFilter: "",
  catFilter: "",
  ruleFilter: "",
  q: "",
  view: "overview",
  showHooks: false,
  showTech: false,
  overview: null,
  tasks: [],
  scorecard: null,
  mistakes: [],
  events: [],
  charts: {},
};

const esc = (s) =>
  String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

function roleInfo(role) {
  const k = String(role || "unknown").toLowerCase();
  return ROLE_META[k] || { name: role || "Unclaimed", icon: "bot" };
}

function agentChip(role) {
  if (!role || role === "unclaimed") return `<span class="muted">Unclaimed</span>`;
  const r = roleInfo(role);
  return `<span class="agent-chip"><span class="avatar-sm"><i data-lucide="${r.icon}"></i></span><span>${esc(r.name)}</span></span>`;
}

function statusBadge(val) {
  const v = String(val || "").toLowerCase();
  if (["done", "approved", "met", "ok", "low", "active", "working"].includes(v)) return "badge-ok";
  if (["waiting-owner", "waiting-review", "review", "medium", "med", "partial", "pending", "alert", "needs your decision", "waiting", "stale"].includes(v)) return "badge-warn";
  if (["high", "critical", "not_met", "blocked", "changes_requested"].includes(v)) return "badge-bad";
  return "badge-neutral";
}

function refreshIcons() {
  if (window.lucide && typeof window.lucide.createIcons === "function") {
    window.lucide.createIcons();
  }
}

function syncUrl() {
  const p = new URLSearchParams();
  if (state.repo) p.set("repo", state.repo);
  if (state.view !== "overview") p.set("view", state.view);
  if (state.roleFilter) p.set("role", state.roleFilter);
  if (state.stageFilter) p.set("stage", state.stageFilter);
  if (state.catFilter) p.set("cat", state.catFilter);
  if (state.ruleFilter) p.set("rule", state.ruleFilter);
  if (state.q) p.set("q", state.q);
  const qs = p.toString();
  window.history.replaceState(null, "", qs ? `?${qs}` : window.location.pathname);
}

function restoreFromUrl() {
  const p = new URLSearchParams(window.location.search);
  state.repo = p.get("repo") || "";
  state.view = p.get("view") || "overview";
  state.roleFilter = p.get("role") || "";
  state.stageFilter = p.get("stage") || "";
  state.catFilter = p.get("cat") || "";
  state.ruleFilter = p.get("rule") || "";
  state.q = p.get("q") || "";
  document.getElementById("taskSearch").value = state.q;
  switchView(state.view, false);
}

function switchView(view, updateUrl = true) {
  state.view = view;
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  document.querySelectorAll(".view-section").forEach((s) => s.classList.toggle("active", s.id === `view-${view}`));
  document.getElementById("sidebar").classList.remove("open");
  document.getElementById("sidebarBackdrop").classList.add("hidden");
  if (updateUrl) syncUrl();
  setTimeout(() => Object.values(state.charts).forEach((c) => c && c.resize && c.resize()), 30);
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}

// A button only for a recorded PR; the console cannot tell whether any other PR exists.
function prButton(item, reviewLabel = "Review") {
  if (!item.pr_url) return "";
  return `<a class="btn btn-xs btn-primary" href="${esc(item.pr_url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">${reviewLabel}</a>`;
}

function dataAge(item) {
  const text = item.data_age_label ? `git data ${item.data_age_label} old` : "fetch time unknown";
  return `<div class="attn-detail" title="Merges after the last fetch are not shown. Run git fetch in this repo.">${esc(text)}</div>`;
}

function emptyFilterHtml(label = "0 match the current filter") {
  return `<div class="empty-state">${esc(label)} — <button class="btn btn-xs" onclick="clearAllFilters()">clear filters</button></div>`;
}

window.clearAllFilters = function clearAllFilters() {
  state.repo = "";
  state.roleFilter = "";
  state.stageFilter = "";
  state.catFilter = "";
  state.ruleFilter = "";
  state.q = "";
  document.getElementById("repoFilter").value = "";
  document.getElementById("taskSearch").value = "";
  refreshAll().catch(console.error);
};

function renderMarkdownSafe(md) {
  const lines = String(md || "").split(/\r?\n/);
  const out = [];
  let inList = false;
  for (const raw of lines) {
    const line = esc(raw).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
    if (/^#{1,3}\s+/.test(raw)) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h3>${line.replace(/^#{1,3}\s+/, "")}</h3>`);
    } else if (/^\s*-\s+\[(x| )\]\s+/i.test(raw)) {
      if (!inList) { out.push("<ul>"); inList = true; }
      const checked = /^\s*-\s+\[x\]/i.test(raw);
      out.push(`<li>${checked ? "[x]" : "[ ]"} ${line.replace(/^\s*-\s+\[(x| )\]\s+/i, "")}</li>`);
    } else if (/^\s*-\s+/.test(raw)) {
      if (!inList) { out.push("<ul>"); inList = true; }
      out.push(`<li>${line.replace(/^\s*-\s+/, "")}</li>`);
    } else if (!raw.trim()) {
      if (inList) { out.push("</ul>"); inList = false; }
    } else {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<p>${line}</p>`);
    }
  }
  if (inList) out.push("</ul>");
  return `<div class="md-view">${out.join("")}</div>`;
}

function sparklineSvg(vals, color) {
  const arr = vals && vals.length ? vals : [0, 0];
  const W = 72, H = 26, max = Math.max(1, ...arr);
  const pts = arr.map((v, i) => {
    const x = arr.length === 1 ? W / 2 : (i * (W - 4)) / (arr.length - 1) + 2;
    const y = H - 3 - ((v / max) * (H - 6));
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  return `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}"><polyline fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" points="${pts}"/></svg>`;
}

function healthRingSvg(pct) {
  const size = 46, r = 17, c = 2 * Math.PI * r;
  const label = `<div style="font-size:9.5px;color:var(--text-muted);text-align:center;margin-top:2px">First-pass</div>`;
  if (pct === null || pct === undefined) {
    return `<div><svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}"><circle cx="23" cy="23" r="${r}" fill="none" stroke="var(--border-subtle)" stroke-width="4"/><text x="23" y="27" text-anchor="middle" fill="var(--text-secondary)" font-size="11" font-weight="600">—</text></svg>${label}</div>`;
  }
  const col = pct >= 80 ? "var(--status-ok)" : pct >= 55 ? "var(--status-warn)" : "var(--status-bad)";
  const offset = c * (1 - pct / 100);
  return `<div><svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}"><circle cx="23" cy="23" r="${r}" fill="none" stroke="var(--border-subtle)" stroke-width="4"/><circle cx="23" cy="23" r="${r}" fill="none" stroke="${col}" stroke-width="4" stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}" transform="rotate(-90 23 23)"/><text x="23" y="26.5" text-anchor="middle" fill="var(--text-primary)" font-size="10.5" font-weight="700">${Math.round(pct)}%</text></svg>${label}</div>`;
}

function renderActiveFilters() {
  const bar = document.getElementById("activeFiltersBar");
  const pills = [];
  if (state.repo) pills.push(`<button class="filter-tag" data-clear="repo">Project: ${esc(state.repo)} ×</button>`);
  if (state.roleFilter) pills.push(`<button class="filter-tag" data-clear="role">Role: ${esc(roleInfo(state.roleFilter).name)} ×</button>`);
  if (state.stageFilter) pills.push(`<button class="filter-tag" data-clear="stage">Stage: ${esc(state.stageFilter)} ×</button>`);
  if (state.catFilter) pills.push(`<button class="filter-tag" data-clear="cat">Category: ${esc(state.catFilter)} ×</button>`);
  if (state.ruleFilter) pills.push(`<button class="filter-tag" data-clear="rule">Rule: ${esc(state.ruleFilter)} ×</button>`);
  if (state.q) pills.push(`<button class="filter-tag" data-clear="q">Search: ${esc(state.q)} ×</button>`);
  bar.classList.toggle("hidden", pills.length === 0);
  bar.innerHTML = pills.join("");
  bar.querySelectorAll("[data-clear]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.clear;
      if (k === "repo") { state.repo = ""; document.getElementById("repoFilter").value = ""; }
      if (k === "role") state.roleFilter = "";
      if (k === "stage") state.stageFilter = "";
      if (k === "cat") state.catFilter = "";
      if (k === "rule") state.ruleFilter = "";
      if (k === "q") { state.q = ""; document.getElementById("taskSearch").value = ""; }
      refreshAll().catch(console.error);
    });
  });
}

function renderKpis(ov, charts) {
  const tl = charts.timeline || [];
  const prePct = ov.attribution?.pre_fix?.role_pct;
  const postPct = ov.attribution?.post_fix?.role_pct ?? ov.role_attributed_pct;
  const hasEv = ov.total_events > 0;
  const tiles = [
    { label: "Tasks Done", val: ov.done_tasks, sub: `${ov.open_tasks} open · ${ov.waiting_owner_tasks} needs decision`, spark: tl.map((b) => b.actions), col: "#22c55e", view: "tasks" },
    { label: "First-Pass Approval", val: ov.first_pass_pct !== null ? `${ov.first_pass_pct}%` : "—", sub: "Approved on 1st review", spark: tl.map((b) => b.actions), col: "#3b82f6", view: "quality" },
    { label: "Tracking Quality", val: hasEv && postPct !== null ? `${postPct}%` : "—", sub: prePct !== null ? `Before fix: ${prePct}%` : "Post-fix rate", spark: (charts.attribution_trend || []).map((b) => b.role_pct), col: (postPct || 0) >= 95 ? "#22c55e" : "#f59e0b", view: "overview" },
    { label: "Guardrail Blocks", val: hasEv ? ov.guardrail_blocks : "—", sub: `${ov.enforcement_overrides} owner actions`, spark: tl.map((b) => b.blocks), col: "#f59e0b", view: "quality" },
    { label: "Total Cost", val: ov.has_token_data && ov.cost_usd !== null ? `$${Number(ov.cost_usd).toFixed(4)}` : "no data", sub: ov.has_token_data ? `${ov.tokens_recorded} tokens` : "0 recorded runs yet", spark: [0, 0], col: "#3b82f6", view: "quality" },
  ];

  const el = document.getElementById("kpiStrip");
  el.innerHTML = tiles.map((t, i) => `
    <button class="kpi-tile" data-kpi="${i}">
      <div>
        <div class="kpi-label">${esc(t.label)}</div>
        <div class="kpi-val num">${esc(t.val)}</div>
        <div class="kpi-sub">${esc(t.sub)}</div>
      </div>
      ${sparklineSvg(t.spark, t.col)}
    </button>
  `).join("");
  el.querySelectorAll("[data-kpi]").forEach((b) => b.addEventListener("click", () => switchView(tiles[Number(b.dataset.kpi)].view)));
}

function approvalButtons(it) {
  if (!state.me?.server_mode || state.me?.org_role !== "admin" || it.kind !== "waiting-owner") return "";
  const rid = esc(it.repo_id || it.repo || "");
  const tid = esc(it.task_id || "");
  const prn = esc(String(it.pr_number || ""));
  const sha = esc(it.commit_sha || "");
  return `<div class="attn-actions">
    <button class="btn btn-xs btn-primary" data-app-act="approve" data-rid="${rid}" data-tid="${tid}" data-pr="${prn}" data-sha="${sha}">Approve</button>
    <button class="btn btn-xs" data-app-act="request_changes" data-rid="${rid}" data-tid="${tid}" data-pr="${prn}" data-sha="${sha}">Changes</button>
  </div>`;
}

function renderOverview(ov) {
  const items = ov.attention || [];
  const attnEl = document.getElementById("attentionList");
  const noRepos = state.me?.server_mode && !(ov.repos || []).length;
  attnEl.innerHTML = items.length
    ? items.map((it, i) => `
      <div class="attn-card sev-${esc(it.severity)}" data-attn="${i}">
        <div style="min-width:0">
          <div class="attn-title clamp-2" title="${esc(it.title)}">${esc(it.title)}</div>
          <div class="attn-detail clamp-2" title="${esc(it.detail)}">${esc(it.detail)}</div>
          ${it.kind === "waiting-owner" || it.kind === "waiting-review" ? dataAge(it) : ""}
        </div>
        <div class="attn-actions">
          ${prButton(it, `Review <i data-lucide="external-link"></i>`)}
          ${approvalButtons(it)}
        </div>
      </div>`).join("")
    : noRepos
      ? `<div class="empty-state"><strong>Welcome to AgentKit Console</strong><br><span class="muted">No projects connected in this workspace yet.</span><div style="margin-top:10px"><button class="btn btn-primary btn-xs" id="emptyOnboardBtn">Connect GitHub or Add Project</button></div></div>`
      : emptyFilterHtml("No active blockers or decisions");

  document.getElementById("emptyOnboardBtn")?.addEventListener("click", () => openWorkspaceDrawer().catch(console.error));

  attnEl.querySelectorAll("[data-app-act]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const action = btn.dataset.appAct;
      const reason = action === "request_changes" ? (window.prompt("Reason for requesting changes:") || "") : "";
      if (action === "request_changes" && !reason.trim()) return;
      btn.disabled = true;
      const res = await fetch("/api/approvals", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          repo_id: btn.dataset.rid,
          task_id: btn.dataset.tid,
          pr_number: btn.dataset.pr ? Number(btn.dataset.pr) : null,
          commit_sha: btn.dataset.sha || "",
          action,
          reason,
          merge: action === "approve",
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        window.alert(err.detail || "Approval failed");
        btn.disabled = false;
        return;
      }
      await refreshAll();
    });
  });

  attnEl.querySelectorAll("[data-attn]").forEach((card) => {
    card.addEventListener("click", () => {
      const it = items[Number(card.dataset.attn)];
      if (!it) return;
      if (it.task_id) {
        const t = state.tasks.find((x) => x.task_id === it.task_id && x.repo_id === it.repo_id);
        if (t) return openTaskDrawer(t);
      }
      if (it.kind === "cto_review") {
        const r = (state.overview.repos || []).find((x) => x.repo_id === it.repo_id);
        if (r && r.latest_tech_review) return openTechReviewDrawer(r.repo_id, r.latest_tech_review);
      }
      if (it.category) { state.catFilter = it.category; refreshAll().catch(console.error); }
    });
  });

  const own = ov.owner_activity;
  document.getElementById("ownerPanel").innerHTML = own
    ? `<div class="md-box" style="margin:0">
        <div style="display:flex;justify-content:space-between;align-items:center">
          ${agentChip("owner")}
          <span class="badge badge-neutral num">${own.events} actions</span>
        </div>
        <div class="muted" style="margin-top:8px">Latest: <b>${esc(own.latest_task || "—")}</b></div>
        <div style="margin-top:10px"><button class="btn btn-xs" id="filterOwnerBtn">Filter Owner Activity</button></div>
      </div>`
    : `<div class="empty-state">No direct owner actions in current filter.</div>`;
  document.getElementById("filterOwnerBtn")?.addEventListener("click", () => {
    state.roleFilter = state.roleFilter === "owner" ? "" : "owner";
    refreshAll().catch(console.error);
  });

  const pre = ov.overview.attribution?.pre_fix?.role_pct;
  const post = ov.overview.attribution?.post_fix?.role_pct;
  document.getElementById("attrHeadlineSub").textContent =
    pre !== null && post !== null ? `Before fix: ${pre}% · After fix: ${post}%` : "Tracking quality over time";
}

function renderOverviewAgents(sc) {
  const counts = sc.agent_status_counts || {};
  const bar = document.getElementById("overviewAgentStatusBar");
  bar.innerHTML = ["working", "waiting", "blocked", "idle", "stale"].map((st) => {
    const cnt = counts[st] || 0;
    const active = state.statusFilter === st ? "btn-primary" : "";
    return `<button class="btn btn-xs ${active}" data-ov-st="${st}"><span class="num">${cnt}</span> ${st}</button>`;
  }).join("");
  bar.querySelectorAll("[data-ov-st]").forEach((b) => b.addEventListener("click", () => {
    state.statusFilter = state.statusFilter === b.dataset.ovSt ? "" : b.dataset.ovSt;
    renderOverviewAgents(state.scorecard);
    renderAgents(state.scorecard);
    refreshIcons();
  }));

  const agents = (sc.scorecard || []).filter((a) => !state.statusFilter || a.status === state.statusFilter);
  const grid = document.getElementById("overviewAgentsGrid");
  grid.innerHTML = agents.length
    ? agents.map((r, i) => {
        const info = roleInfo(r.agent);
        const sel = state.roleFilter === r.agent ? "selected" : "";
        return `
        <button class="agent-compact-card ${sel}" data-ov-ag="${i}">
          <div class="agent-top">
            <div class="agent-id">
              <span class="avatar-sm"><i data-lucide="${info.icon}"></i></span>
              <div class="agent-name">${esc(info.name)}</div>
            </div>
            <span class="badge ${statusBadge(r.status)}">${esc(r.status_duration_label || r.status)}</span>
          </div>
          <div class="compact-stats">
            <span>Task: <b>${esc(r.current_task)}</b></span>
            <span class="num">Done ${r.tasks_done} · Pend ${r.pending_count} · Err ${r.mistakes}</span>
          </div>
        </button>`;
      }).join("")
    : emptyFilterHtml("0 agent roles match the current filter");

  grid.querySelectorAll("[data-ov-ag]").forEach((btn) => {
    btn.addEventListener("click", () => openAgentDrawer(agents[Number(btn.dataset.ovAg)]));
  });
}

function renderAgents(sc) {
  const counts = sc.agent_status_counts || {};
  const sbar = document.getElementById("agentStatusBar");
  sbar.innerHTML = ["working", "waiting", "blocked", "idle", "stale"].map((st) => {
    const cnt = counts[st] || 0;
    const active = state.statusFilter === st ? "btn-primary" : "";
    return `<button class="btn btn-xs ${active}" data-st="${st}"><span class="num">${cnt}</span> ${st}</button>`;
  }).join("");
  sbar.querySelectorAll("[data-st]").forEach((b) => b.addEventListener("click", () => {
    state.statusFilter = state.statusFilter === b.dataset.st ? "" : b.dataset.st;
    renderAgents(state.scorecard);
    refreshIcons();
  }));

  const agents = (sc.scorecard || []).filter((a) => !state.statusFilter || a.status === state.statusFilter);
  const maxDone = Math.max(1, ...agents.map((a) => a.tasks_done || 0));
  const grid = document.getElementById("agentsGrid");
  grid.innerHTML = agents.length
    ? agents.map((r, i) => {
        const info = roleInfo(r.agent);
        const sel = state.roleFilter === r.agent ? "selected" : "";
        const barW = Math.round(((r.tasks_done || 0) * 100) / maxDone);
        return `
        <button class="agent-card ${sel}" data-ag="${i}">
          <div class="agent-top">
            <div class="agent-id">
              <span class="avatar"><i data-lucide="${info.icon}"></i></span>
              <div style="min-width:0">
                <div class="agent-name">${esc(info.name)}</div>
                <span class="badge ${statusBadge(r.status)}">${esc(r.status_duration_label || r.status)}</span>
              </div>
            </div>
            ${healthRingSvg(r.health_pct)}
          </div>
          <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--text-secondary);margin-top:8px">
            <span>Tasks completed</span><b class="num">${r.tasks_done} / ${maxDone} max</b>
          </div>
          <div class="bar-bg" style="margin-top:4px"><div class="bar-fill" style="width:${barW}%"></div></div>
          <div class="pill-strip" style="margin-top:8px">
            <span class="badge badge-neutral">Current: ${esc(r.current_task)} (${esc(r.current_stage)})</span>
            <span class="badge badge-neutral num">Pending: ${r.pending_count}</span>
            <span class="badge badge-neutral num">Done (7d): ${r.completed_week}</span>
            <span class="badge ${r.mistakes > 0 ? "badge-bad" : "badge-neutral"} num">Mistakes: ${r.mistakes}</span>
            <span class="badge badge-neutral num">Last active: ${esc(r.last_activity_label)}</span>
          </div>
          <div class="model-rows">
            ${r.models.map((m) => `
              <div class="model-row">
                <span>Model: ${esc(m.model)}</span>
                <span class="num">${m.events} ev · ${m.mistakes} err · ${m.tokens_recorded !== null ? `${m.tokens_recorded} tok` : "no data"}</span>
              </div>`).join("")}
          </div>
        </button>`;
      }).join("")
    : emptyFilterHtml("0 agent roles match the current filter");

  grid.querySelectorAll("[data-ag]").forEach((btn) => {
    btn.addEventListener("click", () => openAgentDrawer(agents[Number(btn.dataset.ag)]));
  });

  const sys = sc.system_scorecard || [];
  const sm = sc.system_meta || {};
  const sysPills = sys.map((s) => {
    const info = roleInfo(s.agent);
    if (s.agent === "unknown") {
      return `
        <button class="sys-pill" data-sys="unknown"><i data-lucide="${info.icon}"></i><span>Legacy (before fix)</span><span class="muted num">${sm.legacy_unattributed ?? s.events}</span></button>
        <span class="sys-pill"><i data-lucide="alert-circle"></i><span>Post-fix unattributed</span><span class="muted num">${sm.post_fix_unattributed ?? 0}</span></span>`;
    }
    return `<button class="sys-pill" data-sys="${esc(s.agent)}"><i data-lucide="${info.icon}"></i><span>${esc(info.name)}</span><span class="muted num">${s.events}</span></button>`;
  });
  sysPills.push(`<span class="sys-pill"><i data-lucide="clock"></i><span>Stale sessions</span><span class="muted num">${sm.stale_sessions ?? 0}</span></span>`);
  document.getElementById("systemStrip").innerHTML = sysPills.join("");
  document.querySelectorAll("[data-sys]").forEach((b) => b.addEventListener("click", () => {
    state.roleFilter = state.roleFilter === b.dataset.sys ? "" : b.dataset.sys;
    refreshAll().catch(console.error);
  }));
}

function renderKanban() {
  const queues = [
    ["backlog", "Backlog"],
    ["in-progress", "In Progress"],
    ["review", "In Review"],
    ["waiting-review", "Waiting Review"],
    ["waiting-owner", "Needs your decision"],
    ["done", "Done"],
  ];
  const rk = document.getElementById("taskRiskFilter").value;
  const rows = state.tasks.filter((t) => !rk || t.risk.toLowerCase() === rk);
  const board = document.getElementById("kanbanBoard");

  if (!rows.length) {
    board.innerHTML = `<div style="grid-column:1/-1">${emptyFilterHtml()}</div>`;
    return;
  }

  board.innerHTML = queues.map(([col, label]) => {
    const colTasks = rows.filter((t) => t.status === col);
    return `
    <div class="kanban-col">
      <div class="kanban-head"><span>${esc(label)}</span><span class="num">${colTasks.length}</span></div>
      <div class="kanban-cards">
        ${colTasks.map((t) => `
          <div class="k-card risk-${esc(t.risk.toLowerCase())}" data-tid="${esc(t.task_id)}" data-rid="${esc(t.repo_id)}">
            <div class="k-top">
              <span class="num">${esc(t.task_id)}</span>
              <span class="muted num">${esc(t.age_label)}</span>
            </div>
            <div class="k-title clamp-2" title="${esc(t.title)}">${esc(t.title.replace(/^[A-Z]+-\S+\s*:?\s*/i, ""))}</div>
            <div class="k-foot">
              ${agentChip(t.owner_agent)}
              <span class="badge ${statusBadge(t.risk)}">${esc(t.risk)}</span>
              ${col === "waiting-owner" ? prButton(t) : ""}
            </div>
          </div>`).join("") || `<div class="muted" style="font-size:11.5px">Empty</div>`}
      </div>
    </div>`;
  }).join("");

  board.querySelectorAll(".k-card").forEach((c) => {
    c.addEventListener("click", () => {
      const t = state.tasks.find((x) => x.task_id === c.dataset.tid && x.repo_id === c.dataset.rid);
      if (t) openTaskDrawer(t);
    });
  });
}

function renderProjects(repos) {
  const sel = document.getElementById("repoFilter");
  sel.innerHTML = `<option value="">All Projects (${repos.length})</option>` +
    repos.map((r) => `<option value="${esc(r.repo_id)}">${esc(r.name)}</option>`).join("");
  if (state.repo) sel.value = state.repo;

  document.getElementById("projectsGrid").innerHTML = repos.map((r) => `
    <div class="project-card ${state.repo === r.repo_id ? "selected" : ""}" data-proj="${esc(r.repo_id)}">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
        <div style="font-size:16px;font-weight:700">${esc(r.name)}</div>
        <span class="badge badge-neutral">Setup: ${esc(r.setup_level)}</span>
      </div>
      <div class="muted" style="margin-top:8px">Sellable readiness: <b class="num">${esc(r.sellable_status)}</b>${r.sellable_total ? ` (${r.sellable_done}/${r.sellable_total})` : ""}</div>
      <div class="muted" style="margin-top:4px">Tracking quality: <b class="num">${r.role_attributed_pct !== null ? `${r.role_attributed_pct}%` : "—"}</b> · Open tasks: <b class="num">${r.open_tasks_count}</b></div>
      ${dataAge(r)}
      <div class="tech-only muted mono" style="margin-top:8px">${esc(r.path)} · ${r.has_state_db ? "state.db (ro)" : "JSONL"}</div>
    </div>`).join("");

  document.querySelectorAll("[data-proj]").forEach((c) => c.addEventListener("click", () => {
    state.repo = state.repo === c.dataset.proj ? "" : c.dataset.proj;
    refreshAll().catch(console.error);
  }));
}

function drawChart(domId, option, onClick) {
  const el = document.getElementById(domId);
  if (!el || !window.echarts) return;
  const themeDark = document.documentElement.getAttribute("data-theme") !== "light";
  const textCol = themeDark ? "#94a3b8" : "#475569";
  const gridCol = themeDark ? "rgba(148,163,184,0.12)" : "rgba(15,23,42,0.08)";
  let chart = state.charts[domId];
  if (!chart) {
    chart = window.echarts.init(el);
    state.charts[domId] = chart;
  }
  chart.off("click");
  if (onClick) chart.on("click", onClick);
  chart.setOption({
    backgroundColor: "transparent",
    textStyle: { color: textCol, fontFamily: "Inter, sans-serif" },
    tooltip: { trigger: "axis", backgroundColor: themeDark ? "#0f172a" : "#ffffff", borderColor: "rgba(59,130,246,0.4)", textStyle: { color: themeDark ? "#f1f5f9" : "#0f172a" } },
    grid: { left: 48, right: 18, top: 28, bottom: 32, containLabel: true },
    ...option,
    xAxis: option.xAxis ? { axisLine: { lineStyle: { color: gridCol } }, splitLine: { lineStyle: { color: gridCol } }, ...option.xAxis } : undefined,
    yAxis: option.yAxis ? { axisLine: { lineStyle: { color: gridCol } }, splitLine: { lineStyle: { color: gridCol } }, ...option.yAxis } : undefined,
  }, true);
}

function renderAllCharts(charts) {
  const tpa = (charts.tasks_per_agent || []).slice(0, 8);
  drawChart("chartOverviewTasks", {
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    legend: { textStyle: { fontSize: 11 } },
    xAxis: { type: "value" },
    yAxis: { type: "category", data: tpa.map((r) => roleInfo(r.agent).name) },
    series: [
      { name: "Done", type: "bar", stack: "t", itemStyle: { color: "#22c55e" }, data: tpa.map((r) => r.done) },
      { name: "Active", type: "bar", stack: "t", itemStyle: { color: "#3b82f6" }, data: tpa.map((r) => r.active) },
      { name: "Needs Decision", type: "bar", stack: "t", itemStyle: { color: "#f59e0b" }, data: tpa.map((r) => r.waiting) },
      { name: "Backlog", type: "bar", stack: "t", itemStyle: { color: "#64748b" }, data: tpa.map((r) => r.backlog) },
    ],
  }, (p) => {
    const row = tpa[p.dataIndex];
    if (row) { state.roleFilter = state.roleFilter === row.agent ? "" : row.agent; refreshAll().catch(console.error); }
  });

  const tr = charts.attribution_trend || [];
  drawChart("chartOverviewAttr", {
    xAxis: { type: "category", data: tr.map((x) => x.bucket.slice(6)) },
    yAxis: { type: "value", min: 0, max: 100, axisLabel: { formatter: "{value}%" } },
    series: [{
      name: "Tracking quality %", type: "line", smooth: true,
      itemStyle: { color: "#3b82f6" }, areaStyle: { color: "rgba(59,130,246,0.16)" },
      data: tr.map((x) => x.role_pct),
      markLine: {
        silent: true,
        symbol: "none",
        lineStyle: { color: "#22c55e", type: "dashed" },
        label: { position: "insideEndTop", formatter: "Target 95%", color: "#22c55e", fontSize: 10.5 },
        data: [{ yAxis: 95 }],
      },
    }],
  });

  const mc = charts.mistake_categories || [];
  drawChart("chartMistakes", {
    xAxis: { type: "category", data: mc.map((c) => c.category), axisLabel: { rotate: 18 } },
    yAxis: { type: "value" },
    series: [{ name: "Mistakes", type: "bar", itemStyle: { color: "#ef4444", borderRadius: [4, 4, 0, 0] }, data: mc.map((c) => c.count) }],
  }, (p) => {
    const cat = mc[p.dataIndex]?.category;
    if (cat) { state.catFilter = state.catFilter === cat ? "" : cat; refreshAll().catch(console.error); }
  });

  const bvo = (charts.blocks_vs_overrides || []).slice(0, 8);
  drawChart("chartRules", {
    legend: { textStyle: { fontSize: 11 } },
    xAxis: { type: "value" },
    yAxis: { type: "category", data: bvo.map((r) => r.rule) },
    series: [
      { name: "Blocks", type: "bar", itemStyle: { color: "#ef4444" }, data: bvo.map((r) => r.blocks) },
      { name: "Owner Overrides", type: "bar", itemStyle: { color: "#f59e0b" }, data: bvo.map((r) => r.overrides) },
    ],
  }, (p) => {
    const rule = bvo[p.dataIndex]?.rule;
    if (rule) { state.ruleFilter = state.ruleFilter === rule ? "" : rule; refreshAll().catch(console.error); }
  });

  const tl = charts.timeline || [];
  drawChart("chartVelocity", {
    legend: { textStyle: { fontSize: 11 } },
    xAxis: { type: "category", data: tl.map((b) => b.bucket.slice(6)) },
    yAxis: { type: "value" },
    series: [
      { name: "Actions", type: "bar", stack: "v", itemStyle: { color: "#3b82f6" }, data: tl.map((b) => b.actions) },
      { name: "Blocks", type: "bar", stack: "v", itemStyle: { color: "#f59e0b" }, data: tl.map((b) => b.blocks) },
      { name: "Mistakes", type: "bar", stack: "v", itemStyle: { color: "#ef4444" }, data: tl.map((b) => b.mistakes) },
    ],
  });

  const cpt = charts.cost_per_task || [];
  if (!cpt.length) {
    if (state.charts.chartCost) { state.charts.chartCost.dispose(); delete state.charts.chartCost; }
    document.getElementById("chartCost").innerHTML = `<div class="empty-state">no data — 0 claude -p --output-format json token/cost events recorded yet</div>`;
  } else {
    drawChart("chartCost", {
      xAxis: { type: "category", data: cpt.map((c) => c.task_id) },
      yAxis: { type: "value", axisLabel: { formatter: "${value}" } },
      series: [{ name: "Cost USD", type: "bar", itemStyle: { color: "#3b82f6" }, data: cpt.map((c) => c.cost_usd || 0) }],
    });
  }
}

function renderActivity(repos, events, mistakes, sc) {
  const chips = [];
  (repos || []).forEach((r) => {
    (r.tech_reviews || []).forEach((name) => chips.push(`<button class="sys-pill" data-tr="${esc(r.repo_id)}|${esc(name)}"><i data-lucide="file-check"></i><span>${esc(r.name)} · CTO Review ${esc(name.replace(".md",""))}</span></button>`));
    (r.discussions || []).forEach((name) => chips.push(`<button class="sys-pill" data-dc="${esc(r.repo_id)}|${esc(name)}"><i data-lucide="message-square"></i><span>${esc(r.name)} · ${esc(name.replace(".md",""))}</span></button>`));
  });
  const dl = document.getElementById("discussionsList");
  dl.innerHTML = chips.join("") || `<span class="muted">No discussion threads.</span>`;
  dl.querySelectorAll("[data-tr]").forEach((b) => b.addEventListener("click", () => { const [r, n] = b.dataset.tr.split("|"); openTechReviewDrawer(r, n); }));
  dl.querySelectorAll("[data-dc]").forEach((b) => b.addEventListener("click", () => { const [r, n] = b.dataset.dc.split("|"); openDiscussionDrawer(r, n); }));

  document.getElementById("eventsCountBadge").textContent = events.length;
  document.getElementById("eventsBody").innerHTML = events.length
    ? events.map((e) => `<tr><td class="mono">${esc(e.ts.slice(0, 19))}</td><td>${esc(e.repo)}</td><td>${agentChip(e.agent)}</td><td><b>${esc(e.task_id)}</b></td><td class="mono">${esc(e.event_type)}</td><td class="clamp-2" title="${esc(e.summary)}">${esc(e.summary)}</td><td><span class="badge ${statusBadge(e.result)}">${esc(e.result)}</span></td></tr>`).join("")
    : `<tr><td colspan="7">${emptyFilterHtml()}</td></tr>`;

  document.getElementById("mistakesCountBadge").textContent = mistakes.length;
  document.getElementById("mistakesBody").innerHTML = mistakes.length
    ? mistakes.map((m) => `<tr><td class="mono">${esc(m.ts.slice(0, 19))}</td><td>${esc(m.repo)}</td><td><b>${esc(m.task_id)}</b></td><td>${agentChip(m.agent)}</td><td><span class="badge badge-neutral">${esc(m.category)}</span></td><td><span class="badge ${statusBadge(m.severity)}">${esc(m.severity)}</span></td><td>${esc(m.description)}</td></tr>`).join("")
    : `<tr><td colspan="7">${emptyFilterHtml()}</td></tr>`;

  document.getElementById("blocksCountBadge").textContent = (sc.guardrail_blocks || []).length;
  document.getElementById("blocksBody").innerHTML = (sc.guardrail_blocks || []).length
    ? sc.guardrail_blocks.slice(0, 50).map((b) => `<tr><td class="mono">${esc(b.ts.slice(0, 19))}</td><td>${esc(b.repo)}</td><td>${agentChip(b.agent)}</td><td>${esc(b.summary)}</td></tr>`).join("")
    : `<tr><td colspan="4">${emptyFilterHtml()}</td></tr>`;

  document.getElementById("overridesCountBadge").textContent = (sc.enforcement_overrides || []).length;
  document.getElementById("overridesBody").innerHTML = (sc.enforcement_overrides || []).length
    ? sc.enforcement_overrides.slice(0, 50).map((o) => `<tr><td class="mono">${esc(o.ts.slice(0, 19))}</td><td>${esc(o.repo)}</td><td><b>${esc(o.task_id)}</b></td><td>${esc(o.summary)}</td></tr>`).join("")
    : `<tr><td colspan="4">${emptyFilterHtml()}</td></tr>`;
}

async function openAgentDrawer(r) {
  const info = roleInfo(r.agent);
  const dr = document.getElementById("drawer");
  document.getElementById("drawerTitle").textContent = info.name;
  document.getElementById("drawerMeta").textContent = `${r.tasks_done} done · ${r.mistakes} mistakes · ${r.events} events`;
  let coachingHtml = `<p class="muted">No coaching note found.</p>`;
  for (const repo of state.overview.repos || []) {
    try {
      const c = await fetchJson(`/api/coaching?repo=${encodeURIComponent(repo.repo_id)}&role=${encodeURIComponent(r.agent)}`);
      if (c.content) { coachingHtml = `<div class="md-box">${renderMarkdownSafe(c.content)}</div>`; break; }
    } catch {}
  }
  const am = state.mistakes.filter((m) => m.agent === r.agent);
  const at = state.tasks.filter((t) => t.owner_agent === r.agent);
  document.getElementById("drawerBody").innerHTML = `
    <div style="margin-bottom:12px"><button class="btn btn-xs btn-primary" onclick="filterByRoleAndClose('${esc(r.agent)}')">Filter whole console to ${esc(info.name)}</button></div>
    <h4>CTO Coaching Note</h4>${coachingHtml}
    <h4>Mistakes (${am.length})</h4>
    <div class="md-box">${am.map((m) => `<div><span class="badge ${statusBadge(m.severity)}">${esc(m.severity)}</span> <b>${esc(m.category)}</b> (${esc(m.task_id)}): ${esc(m.description)}</div>`).join("") || '<span class="muted">None</span>'}</div>
    <h4>Tasks (${at.length})</h4>
    <div class="md-box">${at.slice(0, 15).map((t) => `<div><b>${esc(t.task_id)}</b> [${esc(t.status)}] — ${esc(t.title)}</div>`).join("") || '<span class="muted">None</span>'}</div>
  `;
  dr.classList.add("open");
}

window.filterByRoleAndClose = function (role) {
  state.roleFilter = role;
  document.getElementById("drawer").classList.remove("open");
  refreshAll().catch(console.error);
};

async function openTaskDrawer(task) {
  const dr = document.getElementById("drawer");
  document.getElementById("drawerTitle").textContent = `${task.repo} · ${task.task_id}`;
  document.getElementById("drawerMeta").textContent = `${task.status === "waiting-owner" ? "Needs your decision" : task.status} · Risk: ${task.risk} · Age: ${task.age_label} · Rounds: ${task.review_rounds}`;
  let discHtml = `<p class="muted">No discussion thread yet.</p>`;
  if (task.has_discussion && task.discussion_name) {
    try {
      const d = await fetchJson(`/api/discussion?repo=${encodeURIComponent(task.repo_id)}&name=${encodeURIComponent(task.discussion_name)}`);
      discHtml = `<h4>Discussion</h4><div class="md-box">${renderMarkdownSafe(d.content)}</div>`;
    } catch {}
  }
  const prAction = prButton(task, "Review on GitHub");
  document.getElementById("drawerBody").innerHTML = `
    <div class="md-box" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
      <div><b>Expected outcome:</b> ${esc(task.expected_outcome || "—")}<br/><b>Result:</b> <span class="badge ${statusBadge(task.outcome_result)}">${esc(task.outcome_result)}</span> · <b>Tokens:</b> ${task.tokens_recorded !== null ? `${task.tokens_recorded}` : "no data"}</div>
      <div style="display:flex;gap:6px">${prAction}<button class="btn btn-xs" onclick="navigator.clipboard?.writeText('scripts/agents/review-task ${esc(task.task_id)}')">Copy Cmd</button></div>
    </div>
    <h4>Task Brief</h4><div class="md-box">${renderMarkdownSafe(task.body)}</div>
    ${discHtml}
  `;
  dr.classList.add("open");
}

async function openDiscussionDrawer(repoId, name) {
  const dr = document.getElementById("drawer");
  document.getElementById("drawerTitle").textContent = `${repoId} · ${name}`;
  document.getElementById("drawerMeta").textContent = "Discussion thread";
  const d = await fetchJson(`/api/discussion?repo=${encodeURIComponent(repoId)}&name=${encodeURIComponent(name)}`);
  document.getElementById("drawerBody").innerHTML = `<div class="md-box">${renderMarkdownSafe(d.content)}</div>`;
  dr.classList.add("open");
}

async function openTechReviewDrawer(repoId, name) {
  const dr = document.getElementById("drawer");
  document.getElementById("drawerTitle").textContent = `CTO Review · ${name.replace(".md", "")}`;
  document.getElementById("drawerMeta").textContent = `${repoId}`;
  const d = await fetchJson(`/api/tech-review?repo=${encodeURIComponent(repoId)}&name=${encodeURIComponent(name)}`);
  document.getElementById("drawerBody").innerHTML = `<div class="md-box">${renderMarkdownSafe(d.content)}</div>`;
  dr.classList.add("open");
}

async function refreshAll() {
  syncUrl();
  const baseParams = new URLSearchParams();
  if (state.repo) baseParams.set("repo", state.repo);
  if (state.roleFilter) baseParams.set("role", state.roleFilter);
  if (state.stageFilter) baseParams.set("stage", state.stageFilter);
  if (state.catFilter) baseParams.set("cat", state.catFilter);
  if (state.ruleFilter) baseParams.set("rule", state.ruleFilter);
  if (state.q) baseParams.set("q", state.q);
  const qs = baseParams.toString() ? `?${baseParams.toString()}` : "";

  const evParams = new URLSearchParams(baseParams);
  evParams.set("include_hooks", state.showHooks ? "true" : "false");

  const [ov, tData, sc, mData, evData] = await Promise.all([
    fetchJson(`/api/overview${qs}`),
    fetchJson(`/api/tasks${qs}`),
    fetchJson(`/api/scorecard${qs}`),
    fetchJson(`/api/mistakes${qs}`),
    fetchJson(`/api/events?${evParams.toString()}`),
  ]);
  state.overview = ov;
  state.tasks = tData.tasks || [];
  state.scorecard = sc;
  state.mistakes = mData.mistakes || [];
  state.events = evData.events || [];

  renderActiveFilters();
  renderKpis(ov.overview, ov.charts);
  renderOverviewAgents(sc);
  renderOverview(ov);
  renderAgents(sc);
  renderKanban();
  renderProjects(ov.repos || []);
  renderAllCharts(ov.charts);
  renderActivity(ov.repos || [], state.events, state.mistakes, sc);
  document.getElementById("lastUpdated").textContent = `Updated ${new Date().toLocaleTimeString()}`;
  refreshIcons();
}

function openCmdModal() {
  document.getElementById("cmdModal").classList.remove("hidden");
  const inp = document.getElementById("cmdInput");
  inp.value = "";
  renderCmdResults("");
  setTimeout(() => inp.focus(), 20);
}

function renderCmdResults(q) {
  const s = q.trim().toLowerCase();
  const matches = [];
  (state.tasks || []).filter((t) => !s || `${t.task_id} ${t.title}`.toLowerCase().includes(s)).slice(0, 6).forEach((t) => {
    matches.push({ label: `${t.task_id} · ${t.title.slice(0, 50)}`, sub: t.repo, fn: () => openTaskDrawer(t) });
  });
  (state.scorecard?.scorecard || []).filter((r) => !s || r.agent.toLowerCase().includes(s)).slice(0, 4).forEach((r) => {
    matches.push({ label: `Agent: ${roleInfo(r.agent).name}`, sub: `${r.tasks_done} done`, fn: () => openAgentDrawer(r) });
  });
  const el = document.getElementById("cmdResults");
  el.innerHTML = matches.map((m, i) => `<button class="cmd-item" data-cmd="${i}"><span>${esc(m.label)}</span><span class="muted">${esc(m.sub)}</span></button>`).join("") || `<div class="muted" style="padding:10px">No matching task or agent.</div>`;
  el.querySelectorAll("[data-cmd]").forEach((b) => b.addEventListener("click", () => {
    document.getElementById("cmdModal").classList.add("hidden");
    matches[Number(b.dataset.cmd)].fn();
  }));
}

document.querySelectorAll(".nav-item").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));
document.getElementById("menuBtn").addEventListener("click", () => {
  document.getElementById("sidebar").classList.toggle("open");
  document.getElementById("sidebarBackdrop").classList.toggle("hidden");
});
document.getElementById("sidebarBackdrop").addEventListener("click", () => {
  document.getElementById("sidebar").classList.remove("open");
  document.getElementById("sidebarBackdrop").classList.add("hidden");
});
document.getElementById("repoFilter").addEventListener("change", (e) => { state.repo = e.target.value; refreshAll().catch(console.error); });
document.getElementById("taskRiskFilter").addEventListener("change", renderKanban);
document.getElementById("taskSearch").addEventListener("input", (e) => { state.q = e.target.value; refreshAll().catch(console.error); });
document.getElementById("techDetailsToggle").addEventListener("change", (e) => document.body.classList.toggle("show-tech", e.target.checked));
document.getElementById("showHooksToggle").addEventListener("change", (e) => { state.showHooks = e.target.checked; refreshAll().catch(console.error); });
document.getElementById("refreshBtn").addEventListener("click", () => refreshAll().catch(console.error));
document.getElementById("themeBtn").addEventListener("click", () => {
  const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  document.getElementById("themeBtn").innerHTML = `<i data-lucide="${next === "dark" ? "sun" : "moon"}"></i><span>${next === "dark" ? "Light" : "Dark"}</span>`;
  if (state.overview) renderAllCharts(state.overview.charts);
  refreshIcons();
});
document.getElementById("drawerClose").addEventListener("click", () => document.getElementById("drawer").classList.remove("open"));
document.getElementById("cmdTrigger").addEventListener("click", openCmdModal);
document.getElementById("cmdInput").addEventListener("input", (e) => renderCmdResults(e.target.value));
document.getElementById("cmdModal").addEventListener("click", (e) => { if (e.target.id === "cmdModal") e.currentTarget.classList.add("hidden"); });
document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openCmdModal(); }
  else if (e.key === "Escape") {
    document.getElementById("drawer").classList.remove("open");
    document.getElementById("cmdModal").classList.add("hidden");
  }
});
window.addEventListener("resize", () => Object.values(state.charts).forEach((c) => c && c.resize && c.resize()));

async function loadSessionAndTokens() {
  try {
    const me = await fetchJson("/api/me");
    state.me = me;
    const badge = document.getElementById("userBadge");
    const tokBtn = document.getElementById("tokensBtn");
    const teamBtn = document.getElementById("teamBtn");
    const inboxBtn = document.getElementById("inboxBtn");
    const logoutBtn = document.getElementById("logoutBtn");
    const orgSel = document.getElementById("orgSwitcher");
    if (me.user && badge) {
      badge.textContent = `${me.user.name || me.user.email} · ${me.org_role || me.user.role}`;
      badge.classList.remove("hidden");
    }
    if (me.authenticated && logoutBtn) {
      logoutBtn.classList.remove("hidden");
    }
    if (me.server_mode && inboxBtn) {
      inboxBtn.classList.remove("hidden");
    }
    if (me.server_mode && teamBtn) {
      teamBtn.classList.remove("hidden");
    }
    if (me.server_mode && tokBtn && me.org_role !== "readonly") {
      tokBtn.classList.remove("hidden");
    }
    if (me.server_mode && orgSel && (me.orgs || []).length) {
      orgSel.innerHTML = me.orgs
        .map((o) => `<option value="${esc(o.org_id)}" ${me.active_org && o.org_id === me.active_org.org_id ? "selected" : ""}>${esc(o.name)} (${esc(o.role)})</option>`)
        .join("");
      orgSel.classList.remove("hidden");
    }
  } catch (_) {}
}

async function openWorkspaceDrawer() {
  const drawer = document.getElementById("drawer");
  const title = document.getElementById("drawerTitle");
  const meta = document.getElementById("drawerMeta");
  const body = document.getElementById("drawerBody");
  const org = state.me?.active_org;
  const role = state.me?.org_role || "readonly";
  title.textContent = org ? `Workspace: ${org.name}` : "Workspace & Team";
  meta.textContent = `Your role: ${role}`;
  drawer.classList.add("open");

  const data = await fetchJson("/api/orgs/members");
  let ghStatus = { configured: false, installations: [], install_url: "" };
  let ghRepos = [];
  try {
    ghStatus = await fetchJson("/api/github/status");
    if ((ghStatus.installations || []).length && ghStatus.configured) {
      ghRepos = (await fetchJson("/api/github/repos")).repos || [];
    }
  } catch (_) {}
  const isAdmin = role === "admin";
  const membersHtml = (data.members || []).map((m) => `
    <tr>
      <td>${esc(m.name)}</td>
      <td class="muted">${esc(m.email)}</td>
      <td>${isAdmin ? `<select data-mrole="${esc(m.user_id)}">${["admin","member","readonly"].map(r=>`<option value="${r}" ${m.role===r?"selected":""}>${r}</option>`).join("")}</select>` : `<span class="pill">${esc(m.role)}</span>`}</td>
      <td>${isAdmin ? `<button class="btn" data-mrem="${esc(m.user_id)}">Remove</button>` : ""}</td>
    </tr>`).join("");

  body.innerHTML = `
    ${isAdmin ? `
    <div style="margin-bottom:14px">
      <h4>Connect GitHub</h4>
      <div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap;align-items:center">
        ${ghStatus.install_url ? `<a class="btn btn-primary" href="${esc(ghStatus.install_url)}">Install GitHub App</a>` : `<span class="muted">Set GITHUB_APP_ID + GITHUB_APP_SLUG to enable 1-click GitHub App install.</span>`}
        ${(ghStatus.installations || []).length ? `${ghRepos.length ? `<select id="ghRepoName" style="flex:1;min-width:160px;padding:6px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)">${ghRepos.map(r=>`<option value="${esc(r.full_name)}">${esc(r.full_name)}</option>`).join("")}</select>` : `<input id="ghRepoName" class="input" placeholder="owner/repo" style="flex:1;min-width:160px;padding:6px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)" />`}<button id="ghConnectBtn" class="btn">Connect &amp; Sync</button><button id="ghSyncAllBtn" class="btn">Sync All</button>` : ""}
      </div>
      <div id="ghSyncOut" class="muted" style="margin-top:6px"></div>
    </div>
    <div style="margin-bottom:14px">
      <h4>Add Project (Manual)</h4>
      <div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap">
        <input id="newProjId" class="input" placeholder="repo id (e.g. my-app)" style="flex:1;min-width:140px;padding:6px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)" />
        <input id="newProjName" class="input" placeholder="Display Name" style="flex:1;min-width:140px;padding:6px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)" />
        <button id="addProjBtn" class="btn btn-primary">Add Project</button>
      </div>
      <div id="newProjOut" class="muted" style="margin-top:8px"></div>
    </div>
    <div style="margin-bottom:14px">
      <h4>Invite Team Member</h4>
      <div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap">
        <input id="invEmail" class="input" placeholder="teammate@example.com" style="flex:1;min-width:160px;padding:6px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)" />
        <select id="invRole" style="padding:6px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)">
          <option value="member">member</option><option value="readonly">readonly</option><option value="admin">admin</option>
        </select>
        <button id="invBtn" class="btn btn-primary">Invite</button>
      </div>
      <div id="invOut" class="muted" style="margin-top:8px"></div>
    </div>` : ""}
    <h4>Members</h4>
    <table class="data-table">
      <thead><tr><th>Name</th><th>Email</th><th>Role</th><th></th></tr></thead>
      <tbody>${membersHtml || '<tr><td colspan="4" class="muted">No members yet.</td></tr>'}</tbody>
    </table>
    <div style="margin-top:14px">
      <h4>Accept Invite Token</h4>
      <div style="display:flex;gap:8px;margin-top:8px">
        <input id="accTok" class="input" placeholder="aki_..." style="flex:1;padding:6px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)" />
        <button id="accBtn" class="btn">Join</button>
      </div>
    </div>`;

  if (isAdmin) {
    const ghBtn = document.getElementById("ghConnectBtn");
    if (ghBtn) {
      ghBtn.addEventListener("click", async () => {
        const full_name = document.getElementById("ghRepoName").value.trim();
        if (!full_name) return;
        const res = await fetch("/api/github/connect-repo", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ full_name }) });
        const out = await res.json();
        document.getElementById("ghSyncOut").textContent = res.ok ? `Synced ${out.synced_tasks} tasks from ${out.full_name}` : (out.detail || "Sync failed");
        if (res.ok) await refreshAll();
      });
    }
    const ghSyncAll = document.getElementById("ghSyncAllBtn");
    if (ghSyncAll) {
      ghSyncAll.addEventListener("click", async () => {
        const res = await fetch("/api/github/sync", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) });
        const out = await res.json();
        document.getElementById("ghSyncOut").textContent = res.ok ? `Synced ${(out.synced || []).length} repo(s)` : (out.detail || "Sync failed");
        if (res.ok) await refreshAll();
      });
    }
    document.getElementById("addProjBtn").addEventListener("click", async () => {
      const repo_id = document.getElementById("newProjId").value.trim();
      const display_name = document.getElementById("newProjName").value.trim() || repo_id;
      if (!repo_id) return;
      const res = await fetch("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ repo_id, display_name }) });
      const out = await res.json();
      if (res.ok && out.ingest_token) {
        document.getElementById("newProjOut").innerHTML = `<pre style="white-space:pre-wrap;word-break:break-all">export AGENTKIT_CONSOLE_URL=${esc(window.location.origin)}\nexport AGENTKIT_INGEST_TOKEN=${esc(out.ingest_token)}</pre>`;
        await refreshAll();
      }
    });
    document.getElementById("invBtn").addEventListener("click", async () => {
      const email = document.getElementById("invEmail").value.trim();
      const r = document.getElementById("invRole").value;
      if (!email) return;
      const res = await fetch("/api/orgs/invites", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, role: r }) });
      const out = await res.json();
      if (res.ok && out.invite_token) {
        document.getElementById("invOut").innerHTML = `<pre style="white-space:pre-wrap;word-break:break-all">Invite token for ${esc(email)} (${esc(r)}): ${esc(out.invite_token)}</pre>`;
      }
    });
    body.querySelectorAll("[data-mrole]").forEach((s) => s.addEventListener("change", async () => {
      await fetch(`/api/orgs/members/${encodeURIComponent(s.dataset.mrole)}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ role: s.value }) });
      await openWorkspaceDrawer();
    }));
    body.querySelectorAll("[data-mrem]").forEach((b) => b.addEventListener("click", async () => {
      await fetch(`/api/orgs/members/${encodeURIComponent(b.dataset.mrem)}`, { method: "DELETE" });
      await openWorkspaceDrawer();
    }));
  }
  document.getElementById("accBtn").addEventListener("click", async () => {
    const token = document.getElementById("accTok").value.trim();
    if (!token) return;
    const res = await fetch("/api/orgs/invites/accept", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }) });
    if (res.ok) window.location.reload();
  });
}

async function openTokensDrawer() {
  const drawer = document.getElementById("drawer");
  const title = document.getElementById("drawerTitle");
  const meta = document.getElementById("drawerMeta");
  const body = document.getElementById("drawerBody");
  const u = state.me?.user;
  title.textContent = "Profile & Ingest Tokens";
  meta.textContent = u ? `${u.email || u.name} · role: ${u.role}` : "Server mode";
  drawer.classList.add("open");

  const data = await fetchJson("/api/tokens");
  const rows = (data.tokens || []).map((t) => `
    <tr>
      <td><code>${esc(t.token_id)}</code></td>
      <td>${esc(t.repo_id)}</td>
      <td>${esc(t.developer_id)}</td>
      <td>${t.revoked_at ? '<span class="pill">revoked</span>' : '<span class="pill">active</span>'}</td>
      <td>${t.revoked_at ? "" : `<button class="btn" data-rot="${esc(t.token_id)}">Rotate</button> <button class="btn" data-rev="${esc(t.token_id)}">Revoke</button>`}</td>
    </tr>`).join("");

  body.innerHTML = `
    <div style="margin-bottom:14px">
      <h4>Generate Write-Only Ingest Token</h4>
      <div style="display:flex;gap:8px;margin-top:8px">
        <input id="newTokRepo" class="input" placeholder="repo id (e.g. sendrin, agentkit)" style="flex:1;padding:6px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)" />
        <button id="genTokBtn" class="btn btn-primary">Create Token</button>
      </div>
      <div id="newTokOut" class="muted" style="margin-top:8px"></div>
    </div>
    <table class="data-table">
      <thead><tr><th>ID</th><th>Repo</th><th>Developer</th><th>Status</th><th>Actions</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="5" class="muted">No tokens yet.</td></tr>'}</tbody>
    </table>`;

  document.getElementById("genTokBtn").addEventListener("click", async () => {
    const repo = document.getElementById("newTokRepo").value.trim();
    if (!repo) return;
    const res = await fetch("/api/tokens", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ repo_id: repo }) });
    const out = await res.json();
    if (res.ok && out.token) {
      const origin = window.location.origin;
      document.getElementById("newTokOut").innerHTML = `
        <div style="padding:10px;border:1px solid var(--border);border-radius:8px;background:var(--surface-2)">
          <div><strong>Copy now (shown once):</strong></div>
          <pre style="white-space:pre-wrap;word-break:break-all;margin:6px 0">export AGENTKIT_CONSOLE_URL=${esc(origin)}\nexport AGENTKIT_INGEST_TOKEN=${esc(out.token)}</pre>
        </div>`;
    }
  });
  body.querySelectorAll("[data-rot]").forEach((b) => b.addEventListener("click", async () => {
    const res = await fetch(`/api/tokens/${encodeURIComponent(b.dataset.rot)}/rotate`, { method: "POST" });
    const out = await res.json();
    await openTokensDrawer();
    if (res.ok && out.token) {
      document.getElementById("newTokOut").innerHTML = `<pre style="white-space:pre-wrap;word-break:break-all">Rotated token: ${esc(out.token)}</pre>`;
    }
  }));
  body.querySelectorAll("[data-rev]").forEach((b) => b.addEventListener("click", async () => {
    await fetch(`/api/tokens/${encodeURIComponent(b.dataset.rev)}/revoke`, { method: "POST" });
    await openTokensDrawer();
  }));
}

async function openInboxDrawer() {
  const drawer = document.getElementById("drawer");
  const title = document.getElementById("drawerTitle");
  const meta = document.getElementById("drawerMeta");
  const body = document.getElementById("drawerBody");
  const isAdmin = (state.me?.org_role || "") === "admin";
  title.textContent = "CEO Requirement Inbox";
  meta.textContent = "Queue requirements for any running AgentKit session to pick up";
  drawer.classList.add("open");

  const [inboxData, reposData] = await Promise.all([fetchJson("/api/inbox"), fetchJson("/api/repos")]);
  const repos = reposData.repos || [];
  const items = inboxData.items || [];
  const repoOpts = repos.map((r) => `<option value="${esc(r.repo_id)}">${esc(r.name || r.repo_id)}</option>`).join("");
  const rowsHtml = items.map((it) => `
    <tr>
      <td><strong>${esc(it.title)}</strong><div class="muted">${esc(it.requirement)}</div></td>
      <td>${esc(it.repo_id)}</td>
      <td><span class="pill">${esc(it.status)}</span>${it.claimed_by ? `<div class="muted">by ${esc(it.claimed_by)}</div>` : ""}</td>
      <td>${it.status_note ? `${esc(it.status_note)}${it.updated_by_role ? ` <span class="muted">(${esc(it.updated_by_role)})</span>` : ""}` : "—"}
        ${isAdmin && it.status === "needs_info" ? `<div style="margin-top:6px"><button class="btn btn-xs" data-ireply="${esc(it.inbox_id)}">Reply</button></div>` : ""}
        ${isAdmin && (it.status === "in_progress" || it.status === "needs_info") ? `<div style="margin-top:6px"><button class="btn btn-xs" data-ireq="${esc(it.inbox_id)}">Requeue</button></div>` : ""}
      </td>
    </tr>`).join("");

  body.innerHTML = `
    ${isAdmin ? `
    <div style="margin-bottom:14px">
      <h4>Post Requirement to Queue</h4>
      <div style="display:flex;flex-direction:column;gap:8px;margin-top:8px">
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <select id="inbRepo" style="padding:6px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)">${repoOpts}</select>
          <select id="inbPrio" style="padding:6px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)">
            <option value="normal">normal</option><option value="high">high</option><option value="urgent">urgent</option><option value="low">low</option>
          </select>
          <input id="inbTitle" class="input" placeholder="Short title (e.g. Add webhook retry)" style="flex:1;min-width:180px;padding:6px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)" />
        </div>
        <textarea id="inbReq" rows="3" placeholder="Describe requirement or acceptance criteria..." style="padding:8px 10px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--text)"></textarea>
        <div><button id="inbSubmit" class="btn btn-primary">Add to Queue</button></div>
      </div>
    </div>` : ""}
    <table class="data-table">
      <thead><tr><th>Requirement</th><th>Project</th><th>Status</th><th>PM / Agent Note</th></tr></thead>
      <tbody>${rowsHtml || '<tr><td colspan="4" class="muted">Inbox queue is empty.</td></tr>'}</tbody>
    </table>`;

  if (isAdmin) {
    document.getElementById("inbSubmit")?.addEventListener("click", async () => {
      const repo_id = document.getElementById("inbRepo").value;
      const priority = document.getElementById("inbPrio").value;
      const t = document.getElementById("inbTitle").value.trim();
      const requirement = document.getElementById("inbReq").value.trim();
      if (!repo_id || !t || !requirement) return;
      const res = await fetch("/api/inbox", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repo_id, title: t, requirement, priority }),
      });
      if (res.ok) await openInboxDrawer();
    });
    body.querySelectorAll("[data-ireply]").forEach((b) => b.addEventListener("click", async () => {
      const note = window.prompt("Reply to agent question:") || "";
      if (!note.trim()) return;
      await fetch(`/api/inbox/${encodeURIComponent(b.dataset.ireply)}/reply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ note }),
      });
      await openInboxDrawer();
    }));
    body.querySelectorAll("[data-ireq]").forEach((b) => b.addEventListener("click", async () => {
      await fetch(`/api/inbox/${encodeURIComponent(b.dataset.ireq)}/requeue`, { method: "POST" });
      await openInboxDrawer();
    }));
  }
}

document.getElementById("inboxBtn").addEventListener("click", () => openInboxDrawer().catch(console.error));
document.getElementById("teamBtn").addEventListener("click", () => openWorkspaceDrawer().catch(console.error));
document.getElementById("orgSwitcher").addEventListener("change", async (e) => {
  await fetch("/api/orgs/switch", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ org_id: e.target.value }) });
  window.location.reload();
});
document.getElementById("tokensBtn").addEventListener("click", () => openTokensDrawer().catch(console.error));
document.getElementById("logoutBtn").addEventListener("click", async () => {
  await fetch("/auth/logout", { method: "POST" });
  window.location.href = "/";
});

restoreFromUrl();
loadSessionAndTokens();
refreshAll().catch((err) => { document.getElementById("lastUpdated").textContent = `Error: ${err.message}`; });
setInterval(() => { if (document.getElementById("autoRefresh").checked) refreshAll().catch(console.error); }, 15000);
