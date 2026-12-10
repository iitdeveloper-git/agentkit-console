const AGENT_META = {
  owner: { name: "Owner (CEO)", icon: "👑", color: "#f59e0b", grad: "linear-gradient(135deg,#f59e0b,#d97706)" },
  cto: { name: "CTO", icon: "🧠", color: "#a855f7", grad: "linear-gradient(135deg,#a855f7,#7e22ce)" },
  "product-manager": { name: "Product Manager", icon: "🧭", color: "#3b82f6", grad: "linear-gradient(135deg,#3b82f6,#1d4ed8)" },
  manager: { name: "Eng Manager", icon: "📋", color: "#06b6d4", grad: "linear-gradient(135deg,#06b6d4,#0e7490)" },
  architect: { name: "Architect", icon: "🏗️", color: "#6366f1", grad: "linear-gradient(135deg,#6366f1,#4338ca)" },
  builder: { name: "Builder", icon: "🔨", color: "#22c55e", grad: "linear-gradient(135deg,#22c55e,#15803d)" },
  reviewer: { name: "Reviewer", icon: "🔍", color: "#ec4899", grad: "linear-gradient(135deg,#ec4899,#be185d)" },
  tester: { name: "Tester", icon: "🧪", color: "#14b8a6", grad: "linear-gradient(135deg,#14b8a6,#0f766e)" },
  security: { name: "Security", icon: "🛡️", color: "#ef4444", grad: "linear-gradient(135deg,#ef4444,#b91c1c)" },
  "ui-ux-designer": { name: "UI/UX Designer", icon: "🎨", color: "#f472b6", grad: "linear-gradient(135deg,#f472b6,#db2777)" },
  "docs-writer": { name: "Docs Writer", icon: "📝", color: "#64748b", grad: "linear-gradient(135deg,#64748b,#334155)" },
  deployer: { name: "Verifier", icon: "🚀", color: "#10b981", grad: "linear-gradient(135deg,#10b981,#047857)" },
  verifier: { name: "Verifier", icon: "🚀", color: "#10b981", grad: "linear-gradient(135deg,#10b981,#047857)" },
  "git-hook": { name: "Git Hook", icon: "🪝", color: "#64748b", grad: "linear-gradient(135deg,#64748b,#475569)" },
  "run-loop": { name: "Run Loop", icon: "🔁", color: "#8b5cf6", grad: "linear-gradient(135deg,#8b5cf6,#6d28d9)" },
  "self-test": { name: "Self Test", icon: "✅", color: "#14b8a6", grad: "linear-gradient(135deg,#14b8a6,#0d9488)" },
  orchestrator: { name: "Orchestrator", icon: "🎛️", color: "#38bdf8", grad: "linear-gradient(135deg,#38bdf8,#0284c7)" },
  unknown: { name: "Unattributed", icon: "❔", color: "#94a3b8", grad: "linear-gradient(135deg,#94a3b8,#475569)" },
};

const state = {
  repo: "",
  roleFilter: "",
  stageFilter: "",
  mistakeCategoryFilter: "",
  ruleFilter: "",
  search: "",
  activeTab: "overview",
  showHooks: false,
  overview: null,
  tasks: [],
  scorecard: null,
  mistakes: [],
  events: [],
};

const esc = (s) =>
  String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

function agentInfo(role) {
  const key = String(role || "unknown").toLowerCase();
  return AGENT_META[key] ? { key, ...AGENT_META[key] } : {
    key, name: role || "Unknown", icon: "🤖", color: "#38bdf8", grad: "linear-gradient(135deg,#38bdf8,#4f46e5)",
  };
}

function agentChip(role) {
  if (!role || role === "unassigned" || role === "—") return `<span class="muted">${esc(role || "—")}</span>`;
  const a = agentInfo(role);
  return `<span class="agent-chip"><span class="avatar-circle-sm" style="background:${a.grad}">${a.icon}</span><span>${esc(a.name)}</span></span>`;
}

function badgeClass(val) {
  const v = String(val || "").toLowerCase();
  if (["done", "approved", "met", "ok", "low", "active"].includes(v)) return "badge-ok";
  if (["waiting-owner", "waiting-review", "review", "medium", "med", "partial", "pending", "alert"].includes(v)) return "badge-warn";
  if (["high", "critical", "not_met", "blocked", "changes_requested"].includes(v)) return "badge-bad";
  return "badge-info";
}

function showToast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  setTimeout(() => t.classList.add("hidden"), 2200);
}

function syncUrl() {
  const p = new URLSearchParams();
  if (state.repo) p.set("repo", state.repo);
  if (state.activeTab !== "overview") p.set("tab", state.activeTab);
  if (state.roleFilter) p.set("role", state.roleFilter);
  if (state.stageFilter) p.set("stage", state.stageFilter);
  if (state.mistakeCategoryFilter) p.set("cat", state.mistakeCategoryFilter);
  if (state.ruleFilter) p.set("rule", state.ruleFilter);
  if (state.search) p.set("q", state.search);
  const qs = p.toString();
  window.history.replaceState(null, "", qs ? `?${qs}` : window.location.pathname);
}

function restoreFromUrl() {
  const p = new URLSearchParams(window.location.search);
  state.repo = p.get("repo") || "";
  state.activeTab = p.get("tab") || "overview";
  state.roleFilter = p.get("role") || "";
  state.stageFilter = p.get("stage") || "";
  state.mistakeCategoryFilter = p.get("cat") || "";
  state.ruleFilter = p.get("rule") || "";
  state.search = p.get("q") || "";
  document.getElementById("taskSearch").value = state.search;
  switchTab(state.activeTab, false);
}

function switchTab(tabName, updateUrl = true) {
  state.activeTab = tabName;
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
  if (updateUrl) syncUrl();
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}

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
      out.push(`<li>${checked ? "✅" : "⬜"} ${line.replace(/^\s*-\s+\[(x| )\]\s+/i, "")}</li>`);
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
  const W = 72, H = 28, max = Math.max(1, ...arr);
  const pts = arr.map((v, i) => {
    const x = arr.length === 1 ? W / 2 : (i * (W - 4)) / (arr.length - 1) + 2;
    const y = H - 3 - ((v / max) * (H - 6));
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  return `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}"><polyline fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" points="${pts}"/></svg>`;
}

function radialSvg(pct, color, size = 46) {
  const r = (size - 8) / 2, c = 2 * Math.PI * r;
  const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
  const offset = c * (1 - clamped / 100);
  return `
    <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
      <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="var(--border)" stroke-width="5"/>
      <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="${color}" stroke-width="5"
        stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}"
        transform="rotate(-90 ${size / 2} ${size / 2})"/>
      <text x="${size / 2}" y="${size / 2 + 3.5}" text-anchor="middle" fill="var(--text)" font-size="10.5" font-weight="800">${Math.round(clamped)}%</text>
    </svg>`;
}

function renderActiveFilters() {
  const bar = document.getElementById("activeFiltersBar");
  const pills = [];
  if (state.repo) pills.push(`<button class="filter-tag" data-clear="repo">Repo: ${esc(state.repo)} ×</button>`);
  if (state.roleFilter) pills.push(`<button class="filter-tag" data-clear="role">Agent: ${esc(state.roleFilter)} ×</button>`);
  if (state.stageFilter) pills.push(`<button class="filter-tag" data-clear="stage">Stage: ${esc(state.stageFilter)} ×</button>`);
  if (state.mistakeCategoryFilter) pills.push(`<button class="filter-tag" data-clear="cat">Category: ${esc(state.mistakeCategoryFilter)} ×</button>`);
  if (state.ruleFilter) pills.push(`<button class="filter-tag" data-clear="rule">Rule: ${esc(state.ruleFilter)} ×</button>`);
  bar.innerHTML = pills.join("");
  bar.querySelectorAll("[data-clear]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.clear;
      if (k === "repo") { state.repo = ""; document.getElementById("repoFilter").value = ""; refreshAll().catch(console.error); return; }
      if (k === "role") state.roleFilter = "";
      if (k === "stage") state.stageFilter = "";
      if (k === "cat") state.mistakeCategoryFilter = "";
      if (k === "rule") state.ruleFilter = "";
      rerenderInteractive();
    });
  });
}

function renderAttention(items) {
  const wrap = document.getElementById("attentionStrip");
  if (!items || !items.length) {
    wrap.innerHTML = `<div class="attention-head"><span>All Clear — No blockers or waiting-owner items</span></div>`;
    return;
  }
  wrap.innerHTML = `
    <div class="attention-head">
      <span>🚨 Needs Attention (${items.length})</span>
      <span class="muted">Click any item to inspect · Review opens GitHub PR</span>
    </div>
    <div class="attention-list">
      ${items.map((it, idx) => {
        const actions = it.pr_url
          ? `<a class="btn btn-xs btn-primary" href="${esc(it.pr_url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">Review PR ↗</a>`
          : "";
        return `
        <div class="attn-card sev-${esc(it.severity)}" data-attn="${idx}">
          <div>
            <div class="attn-title">${esc(it.title)}</div>
            <div class="attn-detail">${esc(it.detail)}</div>
          </div>
          <div class="attn-actions">${actions}</div>
        </div>`;
      }).join("")}
    </div>`;

  wrap.querySelectorAll("[data-attn]").forEach((el) => {
    el.addEventListener("click", () => {
      const it = items[Number(el.dataset.attn)];
      if (!it) return;
      if (it.task_id) {
        const t = state.tasks.find((x) => x.task_id === it.task_id && x.repo_id === it.repo_id);
        if (t) return openTaskDrawer(t);
      }
      if (it.kind === "cto_review") {
        const repo = (state.overview.repos || []).find((r) => r.repo_id === it.repo_id);
        if (repo && repo.latest_tech_review) return openTechReviewDrawer(repo.repo_id, repo.latest_tech_review);
      }
      if (it.agent) return openAgentDrawer(it.agent, "");
      if (it.kind === "category_repeat") {
        state.mistakeCategoryFilter = it.title;
        switchTab("charts");
        rerenderInteractive();
      }
    });
  });
}

function renderKpis(ov, charts) {
  const tl = (charts && charts.timeline) || [];
  const actSpark = tl.map((b) => b.actions);
  const blkSpark = tl.map((b) => b.blocks);
  const attrSpark = ((charts && charts.attribution_trend) || []).map((b) => b.role_pct);
  const prePct = ov.attribution?.pre_fix?.role_pct ?? 0;
  const postPct = ov.attribution?.post_fix?.role_pct ?? ov.role_attributed_pct;
  const costLabel = ov.has_token_data && ov.cost_usd !== null ? `$${Number(ov.cost_usd).toFixed(4)}` : "no data";
  const tokSub = ov.has_token_data && ov.tokens_recorded !== null ? `${ov.tokens_recorded} tokens recorded` : "0 claude -p JSON runs yet";

  const tiles = [
    { label: "Tasks Done", val: ov.done_tasks, sub: `${ov.open_tasks} open · ${ov.waiting_owner_tasks} waiting owner`, spark: actSpark, color: "#22c55e", target: "chart-tasks-agent" },
    { label: "First-Pass %", val: ov.first_pass_pct !== null ? `${ov.first_pass_pct}%` : "no data", sub: "1st review approved", spark: actSpark, color: "#38bdf8", target: "chart-tasks-agent" },
    { label: "Post-Fix Attribution", val: `${postPct}%`, sub: `Pre-fix: ${prePct}% (before b917f48)`, spark: attrSpark, color: postPct >= 95 ? "#22c55e" : "#f59e0b", target: "chart-attribution" },
    { label: "Guardrail Blocks", val: ov.guardrail_blocks, sub: `${ov.enforcement_overrides} owner overrides`, spark: blkSpark, color: "#f59e0b", target: "chart-blocks-overrides" },
    { label: "Total Cost", val: costLabel, sub: tokSub, spark: [0, 0], color: "#a855f7", target: "chart-cost" },
  ];

  const el = document.getElementById("kpiStrip");
  el.innerHTML = tiles.map((t, i) => `
    <button class="kpi-card" data-kpi-idx="${i}">
      <div>
        <div class="kpi-label">${esc(t.label)}</div>
        <div class="kpi-value">${esc(t.val)}</div>
        <div class="kpi-sub">${esc(t.sub)}</div>
      </div>
      ${sparklineSvg(t.spark, t.color)}
    </button>
  `).join("");

  el.querySelectorAll("[data-kpi-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = tiles[Number(btn.dataset.kpiIdx)].target;
      switchTab("charts");
      setTimeout(() => document.getElementById(targetId)?.scrollIntoView({ behavior: "smooth", block: "center" }), 60);
    });
  });
}

function renderAgentCards(sc) {
  const agents = sc.scorecard || [];
  const maxDone = Math.max(1, ...agents.map((a) => a.tasks_done || 0));
  const grid = document.getElementById("agentCardsGrid");
  grid.innerHTML = agents.length
    ? agents.map((r, idx) => {
        const a = agentInfo(r.agent);
        const health = Math.max(15, 100 - r.high_critical_mistakes * 15 - r.mistakes * 5);
        const hCol = health >= 80 ? "#22c55e" : health >= 55 ? "#f59e0b" : "#ef4444";
        const barPct = Math.round(((r.tasks_done || 0) * 100) / maxDone);
        const sel = state.roleFilter === r.agent ? "selected" : "";
        const tokText = r.tokens_recorded !== null ? `${r.tokens_recorded} tok` : "no data";
        return `
        <button class="agent-card ${sel}" data-agent-idx="${idx}">
          <div class="agent-card-top">
            <div class="agent-id-row">
              <span class="avatar-circle" style="background:${a.grad}">${a.icon}</span>
              <div style="min-width:0">
                <div class="agent-title">${esc(a.name)}</div>
                <div class="agent-model">${esc(r.model || "—")} · <span class="badge ${badgeClass(r.status)}">${esc(r.status)}</span></div>
              </div>
            </div>
            ${radialSvg(health, hCol, 46)}
          </div>
          <div class="agent-meta-row">
            <span>Task: <b>${esc(r.latest_task || "idle")}</b></span>
            <span>Mistakes: <b>${r.mistakes}</b></span>
          </div>
          <div class="mini-bar" title="Tasks done: ${r.tasks_done}"><div class="mini-bar-fill" style="width:${barPct}%"></div></div>
          <div class="agent-meta-row">
            <span>Done: ${r.tasks_done} · Ev: ${r.events}</span>
            <span>Tokens: ${esc(tokText)}</span>
          </div>
        </button>`;
      }).join("")
    : `<p class="muted">No agent events recorded yet.</p>`;

  grid.querySelectorAll("[data-agent-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const r = agents[Number(btn.dataset.agentIdx)];
      if (r) openAgentDrawer(r.agent, r.model);
    });
  });

  const sys = sc.system_scorecard || [];
  document.getElementById("systemStrip").innerHTML = sys.map((s) => {
    const a = agentInfo(s.agent);
    return `<button class="sys-pill" data-sys="${esc(s.agent)}"><span>${a.icon}</span><b>${esc(a.name)}</b><span class="muted">${s.events} ev · ${s.mistakes} err</span></button>`;
  }).join("") || `<span class="muted">No system telemetry.</span>`;

  document.querySelectorAll("[data-sys]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.roleFilter = state.roleFilter === btn.dataset.sys ? "" : btn.dataset.sys;
      rerenderInteractive();
    });
  });
}

function renderKanban() {
  const queues = ["backlog", "in-progress", "review", "waiting-review", "waiting-owner", "done"];
  const rk = document.getElementById("taskRiskFilter").value;
  const q = state.search.trim().toLowerCase();

  const filtered = state.tasks.filter((t) => {
    if (state.stageFilter && t.status !== state.stageFilter) return false;
    if (rk && t.risk.toLowerCase() !== rk) return false;
    if (state.roleFilter && (t.owner_agent || "").toLowerCase() !== state.roleFilter.toLowerCase()) return false;
    if (q) {
      const hay = `${t.task_id} ${t.title} ${t.owner_agent} ${t.claimed_by} ${t.repo}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const board = document.getElementById("kanbanBoard");
  board.innerHTML = queues.map((col) => {
    const colTasks = filtered.filter((t) => t.status === col);
    return `
    <div class="kanban-col">
      <div class="kanban-col-head"><span>${esc(col)}</span><span>${colTasks.length}</span></div>
      <div class="kanban-cards">
        ${colTasks.map((t) => {
          const rCls = `risk-${t.risk.toLowerCase()}`;
          const blocker = (col === "waiting-owner" || col === "waiting-review")
            ? `<span class="badge badge-warn">Needs Review</span>`
            : "";
          const reviewLink = (col === "waiting-owner" && t.pr_url)
            ? `<a class="btn btn-xs btn-primary" href="${esc(t.pr_url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">Review ↗</a>`
            : "";
          return `
          <div class="k-card ${rCls}" data-task-id="${esc(t.task_id)}" data-repo-id="${esc(t.repo_id)}">
            <div class="k-card-top">
              <span>${esc(t.task_id)}</span>
              <span class="muted">${esc(t.age_label)}</span>
            </div>
            <div class="k-title">${esc(t.title.replace(/^[A-Z]+-\S+\s*:?\s*/i, ""))}</div>
            <div class="k-foot">
              ${agentChip(t.owner_agent || "unassigned")}
              <span class="badge ${badgeClass(t.risk)}">${esc(t.risk)}</span>
              ${blocker}
              ${reviewLink}
            </div>
          </div>`;
        }).join("") || `<div class="muted" style="font-size:11px">Empty</div>`}
      </div>
    </div>`;
  }).join("");

  board.querySelectorAll(".k-card").forEach((card) => {
    card.addEventListener("click", () => {
      const t = state.tasks.find((x) => x.task_id === card.dataset.taskId && x.repo_id === card.dataset.repoId);
      if (t) openTaskDrawer(t);
    });
  });
}

function renderRepos(repos) {
  const sel = document.getElementById("repoFilter");
  sel.innerHTML = `<option value="">All Repos (${repos.length})</option>` +
    repos.map((r) => `<option value="${esc(r.repo_id)}">${esc(r.name)}</option>`).join("");
  if (state.repo) sel.value = state.repo;

  const cards = document.getElementById("repoCards");
  cards.innerHTML = repos.map((r) => {
    const q = r.queue_counts || {};
    const selCls = state.repo === r.repo_id ? "selected" : "";
    return `
    <div class="repo-card ${selCls}" data-repo-card="${esc(r.repo_id)}">
      <div class="repo-card-row">
        <div>
          <div class="repo-name">${esc(r.name)}</div>
          <div class="repo-path mono">${esc(r.path)}</div>
          <span class="badge badge-info">${esc(r.profile)}</span>
          <span class="pill">${r.has_state_db ? "state.db (mode=ro)" : "JSONL / MD"}</span>
        </div>
        ${radialSvg(r.sellable_pct, r.sellable_pct >= 80 ? "#22c55e" : "#38bdf8", 56)}
      </div>
      <div class="pill-row">
        <span class="pill">post-fix attr: ${esc(r.role_attributed_pct)}%</span>
        <span class="pill">open: ${esc(r.open_tasks_count)}</span>
        <span class="pill">done: ${esc(q.done || 0)}</span>
      </div>
    </div>`;
  }).join("");

  cards.querySelectorAll("[data-repo-card]").forEach((card) => {
    card.addEventListener("click", () => {
      const rid = card.dataset.repoCard;
      state.repo = state.repo === rid ? "" : rid;
      refreshAll().catch(console.error);
    });
  });
}

function renderCharts(charts, ov) {
  // 1. Tasks per Agent (Stacked Bar SVG)
  const tpa = (charts.tasks_per_agent || []).slice(0, 8);
  const tWrap = document.getElementById("tasksPerAgentChart");
  if (!tpa.length) {
    tWrap.innerHTML = `<p class="muted">No task owner data.</p>`;
  } else {
    const W = 520, H = tpa.length * 32 + 24, maxT = Math.max(1, ...tpa.map((x) => x.done + x.active + x.waiting + x.backlog));
    tWrap.innerHTML = `<svg viewBox="0 0 ${W} ${H}">${tpa.map((r, i) => {
      const y = i * 32 + 8, barW = 330, x0 = 140;
      const wDone = (r.done / maxT) * barW, wAct = (r.active / maxT) * barW, wWait = (r.waiting / maxT) * barW, wBack = (r.backlog / maxT) * barW;
      return `
      <g style="cursor:pointer" data-chart-role="${esc(r.agent)}">
        <text x="4" y="${y + 15}" fill="var(--text)" font-size="11" font-weight="600">${esc(agentInfo(r.agent).name.slice(0, 18))}</text>
        <rect x="${x0}" y="${y + 3}" width="${wDone}" height="16" rx="3" fill="#22c55e"/>
        <rect x="${x0 + wDone}" y="${y + 3}" width="${wAct}" height="16" rx="2" fill="#38bdf8"/>
        <rect x="${x0 + wDone + wAct}" y="${y + 3}" width="${wWait}" height="16" rx="2" fill="#f59e0b"/>
        <rect x="${x0 + wDone + wAct + wWait}" y="${y + 3}" width="${wBack}" height="16" rx="2" fill="#64748b"/>
        <text x="${x0 + wDone + wAct + wWait + wBack + 8}" y="${y + 15}" fill="var(--muted)" font-size="10.5">${r.done + r.active + r.waiting + r.backlog}</text>
      </g>`;
    }).join("")}</svg>`;
    tWrap.querySelectorAll("[data-chart-role]").forEach((g) => {
      g.addEventListener("click", () => {
        state.roleFilter = state.roleFilter === g.dataset.chartRole ? "" : g.dataset.chartRole;
        rerenderInteractive();
      });
    });
  }

  // 2. Attribution Trend Line
  const pre = ov.attribution?.pre_fix || {}, post = ov.attribution?.post_fix || {};
  document.getElementById("attrSplitSummary").textContent =
    `Before b917f48: ${pre.role_pct ?? 0}% (${pre.total ?? 0}) · After: ${post.role_pct ?? 0}% (${post.total ?? 0})`;
  const tr = charts.attribution_trend || [];
  const aWrap = document.getElementById("attributionTrendChart");
  if (!tr.length) {
    aWrap.innerHTML = `<p class="muted">No attribution trend data.</p>`;
  } else {
    const W = 520, H = 200, PL = 36, PB = 28, PT = 14, PR = 14, cw = W - PL - PR, ch = H - PT - PB;
    const pts = tr.map((p, i) => {
      const x = tr.length === 1 ? PL + cw / 2 : PL + (i * cw) / (tr.length - 1);
      const y = PT + ch * (1 - p.role_pct / 100);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");
    const y95 = PT + ch * 0.05;
    aWrap.innerHTML = `<svg viewBox="0 0 ${W} ${H}">
      <line x1="${PL}" y1="${y95}" x2="${W - PR}" y2="${y95}" stroke="#22c55e" stroke-dasharray="4 3" stroke-opacity="0.6"/>
      <text x="${PL - 4}" y="${y95 + 3}" text-anchor="end" fill="#22c55e" font-size="9.5">95%</text>
      <polyline fill="none" stroke="#38bdf8" stroke-width="2.5" points="${pts}"/>
      ${tr.map((p, i) => {
        const x = tr.length === 1 ? PL + cw / 2 : PL + (i * cw) / (tr.length - 1);
        const y = PT + ch * (1 - p.role_pct / 100);
        return `<circle cx="${x}" cy="${y}" r="3.5" fill="#38bdf8" data-ap="${i}" style="cursor:pointer"/>`;
      }).join("")}
    </svg>`;
  }

  // 3. Blocks vs Overrides by Rule
  const bvo = charts.blocks_vs_overrides || [];
  const maxR = Math.max(1, ...bvo.map((x) => x.blocks + x.overrides));
  const bWrap = document.getElementById("blocksOverridesChart");
  bWrap.innerHTML = bvo.length
    ? bvo.map((r) => `
      <div class="bar-row ${state.ruleFilter === r.rule ? "selected" : ""}" data-rule="${esc(r.rule)}">
        <div class="bar-meta"><b>${esc(r.rule)}</b><span class="muted">${r.blocks} blocks · ${r.overrides} overrides</span></div>
        <div class="bar-track">
          <div class="bar-fill" style="width:${Math.round((r.blocks * 100) / maxR)}%;background:#ef4444"></div>
          <div class="bar-fill" style="width:${Math.round((r.overrides * 100) / maxR)}%;background:#f59e0b"></div>
        </div>
      </div>`).join("")
    : `<p class="muted">No blocks or overrides logged.</p>`;
  bWrap.querySelectorAll("[data-rule]").forEach((row) => {
    row.addEventListener("click", () => {
      state.ruleFilter = state.ruleFilter === row.dataset.rule ? "" : row.dataset.rule;
      rerenderInteractive();
    });
  });

  // 4. Mistake Categories
  const cats = charts.mistake_categories || [];
  const maxC = Math.max(1, ...cats.map((c) => c.count));
  const mWrap = document.getElementById("mistakeChart");
  mWrap.innerHTML = cats.length
    ? cats.map((c) => `
      <div class="bar-row ${state.mistakeCategoryFilter === c.category ? "selected" : ""}" data-cat="${esc(c.category)}">
        <div class="bar-meta"><b>${esc(c.category)}</b><span class="muted">${c.count} total · ${c.high_critical} high/crit</span></div>
        <div class="bar-track"><div class="bar-fill" style="width:${Math.round((c.count * 100) / maxC)}%;background:linear-gradient(90deg,#f59e0b,#ef4444)"></div></div>
      </div>`).join("")
    : `<p class="muted">Zero mistakes recorded.</p>`;
  mWrap.querySelectorAll("[data-cat]").forEach((row) => {
    row.addEventListener("click", () => {
      state.mistakeCategoryFilter = state.mistakeCategoryFilter === row.dataset.cat ? "" : row.dataset.cat;
      rerenderInteractive();
    });
  });

  // 5. Cost per Task
  const cpt = charts.cost_per_task || [];
  const cWrap = document.getElementById("costPerTaskChart");
  cWrap.innerHTML = cpt.length
    ? cpt.slice(0, 10).map((t) => `<div class="bar-row"><div class="bar-meta"><b>${esc(t.task_id)}</b><span>${t.tokens} tok · ${t.cost_usd !== null ? `$${t.cost_usd.toFixed(4)}` : "no data"}</span></div></div>`).join("")
    : `<div class="md-box"><span class="badge badge-warn">no data</span> <span class="muted">No claude -p --output-format json token/cost events recorded yet after owner-apply-10.</span></div>`;

  // 6. Hourly Velocity
  const tl = charts.timeline || [];
  const vWrap = document.getElementById("timelineChart");
  if (!tl.length) {
    vWrap.innerHTML = `<p class="muted">No timeline buckets yet.</p>`;
  } else {
    const W = 520, H = 200, PL = 34, PB = 30, PT = 12, PR = 10, cw = W - PL - PR, ch = H - PT - PB;
    const maxV = Math.max(1, ...tl.map((b) => b.actions + b.blocks + b.mistakes));
    const step = cw / tl.length, bw = Math.max(10, Math.min(24, step * 0.6));
    vWrap.innerHTML = `<svg viewBox="0 0 ${W} ${H}">${tl.map((b, i) => {
      const cx = PL + step * i + step / 2, x = cx - bw / 2;
      const ha = (b.actions / maxV) * ch, hb = (b.blocks / maxV) * ch, hm = (b.mistakes / maxV) * ch;
      const ya = PT + ch - ha, yb = ya - hb, ym = yb - hm;
      return `<g class="vbar" data-vidx="${i}">
        <rect x="${x}" y="${ya}" width="${bw}" height="${ha}" rx="2" fill="#38bdf8"/>
        <rect x="${x}" y="${yb}" width="${bw}" height="${hb}" rx="2" fill="#f59e0b"/>
        <rect x="${x}" y="${ym}" width="${bw}" height="${hm}" rx="2" fill="#ef4444"/>
        ${i % Math.max(1, Math.ceil(tl.length / 5)) === 0 ? `<text x="${cx}" y="${H - 8}" text-anchor="middle" fill="var(--muted)" font-size="9">${esc(b.bucket.slice(6))}</text>` : ""}
      </g>`;
    }).join("")}</svg>`;
    vWrap.querySelectorAll(".vbar").forEach((g) => {
      g.addEventListener("mousemove", (evt) => {
        const b = tl[Number(g.dataset.vidx)];
        const tt = document.getElementById("chartTooltip");
        tt.innerHTML = `<b>${esc(b.bucket)}</b><br/>Actions: ${b.actions} · Blocks: ${b.blocks} · Mistakes: ${b.mistakes}`;
        tt.classList.remove("hidden");
        tt.style.left = `${Math.min(window.innerWidth - 220, evt.clientX + 12)}px`;
        tt.style.top = `${Math.max(10, evt.clientY - 26)}px`;
      });
      g.addEventListener("mouseleave", () => document.getElementById("chartTooltip").classList.add("hidden"));
    });
  }
}

function renderActivity(repos, events, mistakes, sc) {
  const visibleRepos = state.repo ? repos.filter((r) => r.repo_id === state.repo) : repos;
  const chips = [];
  visibleRepos.forEach((r) => {
    (r.tech_reviews || []).forEach((name) => {
      chips.push(`<button class="chip-btn" data-tr-repo="${esc(r.repo_id)}" data-tr-name="${esc(name)}">🧠 ${esc(r.name)} / tech-review / ${esc(name)}</button>`);
    });
    (r.discussions || []).forEach((name) => {
      chips.push(`<button class="chip-btn" data-disc-repo="${esc(r.repo_id)}" data-disc-name="${esc(name)}">💬 ${esc(r.name)} / ${esc(name)}</button>`);
    });
  });
  const dl = document.getElementById("discussionsList");
  dl.innerHTML = chips.join("") || `<span class="muted">No discussion threads found.</span>`;
  dl.querySelectorAll("[data-disc-name]").forEach((b) => b.addEventListener("click", () => openDiscussionDrawer(b.dataset.discRepo, b.dataset.discName)));
  dl.querySelectorAll("[data-tr-name]").forEach((b) => b.addEventListener("click", () => openTechReviewDrawer(b.dataset.trRepo, b.dataset.trName)));

  const evRows = events.filter((e) => !state.roleFilter || e.agent === state.roleFilter);
  document.getElementById("eventsCountBadge").textContent = evRows.length;
  document.getElementById("eventsBody").innerHTML = evRows.map((e) => `
    <tr>
      <td class="mono">${esc(e.ts.slice(0, 19))}</td><td>${esc(e.repo)}</td><td>${agentChip(e.agent)}</td>
      <td><b>${esc(e.task_id)}</b></td><td class="mono">${esc(e.event_type)}</td><td>${esc(e.summary)}</td>
      <td><span class="badge ${badgeClass(e.result)}">${esc(e.result)}</span></td>
    </tr>`).join("") || `<tr><td colspan="7" class="muted">No events.</td></tr>`;

  const mRows = mistakes.filter((m) => (!state.mistakeCategoryFilter || m.category === state.mistakeCategoryFilter) && (!state.roleFilter || m.agent === state.roleFilter));
  document.getElementById("mistakesCountBadge").textContent = mRows.length;
  document.getElementById("mistakesBody").innerHTML = mRows.map((m) => `
    <tr>
      <td class="mono">${esc(m.ts.slice(0, 19))}</td><td>${esc(m.repo)}</td><td><b>${esc(m.task_id)}</b></td>
      <td>${agentChip(m.agent)}</td><td><span class="badge badge-info">${esc(m.category)}</span></td>
      <td><span class="badge ${badgeClass(m.severity)}">${esc(m.severity)}</span></td>
      <td>${esc(m.description)}<div class="muted">Check: ${esc(m.check_added)}</div></td>
    </tr>`).join("") || `<tr><td colspan="7" class="muted">No mistakes.</td></tr>`;

  document.getElementById("blocksCountBadge").textContent = (sc.guardrail_blocks || []).length;
  document.getElementById("blocksBody").innerHTML = (sc.guardrail_blocks || []).slice(0, 50).map((b) => `
    <tr><td class="mono">${esc(b.ts.slice(0, 19))}</td><td>${esc(b.repo)}</td><td>${agentChip(b.agent)}</td><td>${esc(b.summary)}</td></tr>`).join("");

  document.getElementById("overridesCountBadge").textContent = (sc.enforcement_overrides || []).length;
  document.getElementById("overridesBody").innerHTML = (sc.enforcement_overrides || []).slice(0, 50).map((o) => `
    <tr><td class="mono">${esc(o.ts.slice(0, 19))}</td><td>${esc(o.repo)}</td><td><b>${esc(o.task_id)}</b></td><td>${esc(o.summary)}</td></tr>`).join("");
}

async function openAgentDrawer(role, model) {
  const a = agentInfo(role);
  const dr = document.getElementById("drawer");
  document.getElementById("drawerTitle").textContent = `${a.icon} ${a.name}`;
  document.getElementById("drawerMeta").textContent = `Model: ${model || "mixed"} · Read-only inspector`;

  const agentTasks = state.tasks.filter((t) => (t.owner_agent || "").toLowerCase() === role.toLowerCase());
  const agentMistakes = state.mistakes.filter((m) => (m.agent || "").toLowerCase() === role.toLowerCase());
  const agentEvents = state.events.filter((e) => (e.agent || "").toLowerCase() === role.toLowerCase()).slice(0, 20);

  let coachingHtml = `<p class="muted">No coaching note found for ${esc(role)}.</p>`;
  for (const r of state.overview.repos || []) {
    try {
      const c = await fetchJson(`/api/coaching?repo=${encodeURIComponent(r.repo_id)}&role=${encodeURIComponent(role)}`);
      if (c.content) { coachingHtml = `<div class="md-box">${renderMarkdownSafe(c.content)}</div>`; break; }
    } catch {}
  }

  document.getElementById("drawerBody").innerHTML = `
    <h4>CTO Coaching Note</h4>
    ${coachingHtml}
    <h4>Mistakes (${agentMistakes.length})</h4>
    <div class="md-box">${agentMistakes.map((m) => `<div><span class="badge ${badgeClass(m.severity)}">${esc(m.severity)}</span> <b>${esc(m.category)}</b> (${esc(m.task_id)}): ${esc(m.description)}</div>`).join("") || '<span class="muted">None</span>'}</div>
    <h4>Assigned Tasks (${agentTasks.length})</h4>
    <div class="md-box">${agentTasks.slice(0, 12).map((t) => `<div><b>${esc(t.task_id)}</b> [${esc(t.status)}] — ${esc(t.title)}</div>`).join("") || '<span class="muted">None</span>'}</div>
    <h4>Recent Events (${agentEvents.length})</h4>
    <div class="md-box">${agentEvents.map((e) => `<div class="mono">${esc(e.ts.slice(0, 19))} · ${esc(e.event_type)} · ${esc(e.summary)}</div>`).join("") || '<span class="muted">No non-hook events</span>'}</div>
  `;
  dr.classList.add("open");
  dr.setAttribute("aria-hidden", "false");
}

async function openTaskDrawer(task) {
  const dr = document.getElementById("drawer");
  document.getElementById("drawerTitle").textContent = `${task.repo} · ${task.task_id}`;
  document.getElementById("drawerMeta").textContent = `${task.status} · Risk: ${task.risk} · Age: ${task.age_label} · Review rounds: ${task.review_rounds}`;
  let discHtml = `<p class="muted">No discussion file recorded yet.</p>`;
  if (task.has_discussion && task.discussion_name) {
    try {
      const d = await fetchJson(`/api/discussion?repo=${encodeURIComponent(task.repo_id)}&name=${encodeURIComponent(task.discussion_name)}`);
      discHtml = `<h4>Discussion (${esc(task.discussion_name)})</h4><div class="md-box">${renderMarkdownSafe(d.content)}</div>`;
    } catch {}
  }
  const taskEvents = state.events.filter((e) => e.task_id === task.task_id && e.repo_id === task.repo_id).slice(0, 15);
  const prAction = task.pr_url ? `<a class="btn btn-xs btn-primary" href="${esc(task.pr_url)}" target="_blank" rel="noopener">Review on GitHub ↗</a>` : "";
  const tokLabel = task.tokens_recorded !== null ? `${task.tokens_recorded} tok ($${Number(task.cost_usd || 0).toFixed(4)})` : "no data";

  document.getElementById("drawerBody").innerHTML = `
    <div class="md-box" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
      <div><b>Expected outcome:</b> ${esc(task.expected_outcome || "—")}<br/><b>Result:</b> <span class="badge ${badgeClass(task.outcome_result)}">${esc(task.outcome_result)}</span> · <b>Tokens:</b> ${esc(tokLabel)}</div>
      <div style="display:flex;gap:6px">${prAction}<button class="btn btn-xs" id="copyOwnerCmdBtn">Copy Owner Cmd</button></div>
    </div>
    <h4>Task Brief &amp; Evidence</h4>
    <div class="md-box">${renderMarkdownSafe(task.body)}</div>
    ${discHtml}
    <h4>Task Events (${taskEvents.length})</h4>
    <div class="md-box">${taskEvents.map((e) => `<div class="mono">${esc(e.ts.slice(0, 19))} · ${esc(e.agent)} · ${esc(e.event_type)} · ${esc(e.summary)}</div>`).join("") || '<span class="muted">None</span>'}</div>
  `;
  document.getElementById("copyOwnerCmdBtn")?.addEventListener("click", () => {
    navigator.clipboard?.writeText(`scripts/agents/review-task ${task.task_id}`);
    showToast(`Copied: scripts/agents/review-task ${task.task_id}`);
  });
  dr.classList.add("open");
  dr.setAttribute("aria-hidden", "false");
}

async function openDiscussionDrawer(repoId, name) {
  const dr = document.getElementById("drawer");
  document.getElementById("drawerTitle").textContent = `${repoId} · ${name}`;
  document.getElementById("drawerMeta").textContent = "logs/discussions thread";
  try {
    const d = await fetchJson(`/api/discussion?repo=${encodeURIComponent(repoId)}&name=${encodeURIComponent(name)}`);
    document.getElementById("drawerBody").innerHTML = `<div class="md-box">${renderMarkdownSafe(d.content)}</div>`;
  } catch {
    document.getElementById("drawerBody").innerHTML = `<p class="muted">Failed to load discussion.</p>`;
  }
  dr.classList.add("open");
  dr.setAttribute("aria-hidden", "false");
}

async function openTechReviewDrawer(repoId, name) {
  const dr = document.getElementById("drawer");
  document.getElementById("drawerTitle").textContent = `🧠 CTO Review · ${name}`;
  document.getElementById("drawerMeta").textContent = `${repoId} · logs/tech-review/${name}`;
  try {
    const d = await fetchJson(`/api/tech-review?repo=${encodeURIComponent(repoId)}&name=${encodeURIComponent(name)}`);
    document.getElementById("drawerBody").innerHTML = `<div class="md-box">${renderMarkdownSafe(d.content)}</div>`;
  } catch {
    document.getElementById("drawerBody").innerHTML = `<p class="muted">Failed to load tech review.</p>`;
  }
  dr.classList.add("open");
  dr.setAttribute("aria-hidden", "false");
}

function rerenderInteractive() {
  if (!state.overview || !state.scorecard) return;
  syncUrl();
  renderActiveFilters();
  renderAttention(state.overview.attention || []);
  renderKpis(state.overview.overview, state.overview.charts);
  renderAgentCards(state.scorecard);
  renderKanban();
  renderCharts(state.overview.charts, state.overview.overview);
  renderActivity(state.overview.repos || [], state.events, state.mistakes, state.scorecard);
}

async function refreshAll() {
  const rq = state.repo ? `?repo=${encodeURIComponent(state.repo)}` : "";
  const evQ = `?include_hooks=${state.showHooks ? "true" : "false"}${state.repo ? `&repo=${encodeURIComponent(state.repo)}` : ""}`;
  const [ov, tData, sc, mData, evData] = await Promise.all([
    fetchJson(`/api/overview${rq}`),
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
  renderRepos(ov.repos || []);
  rerenderInteractive();
  document.getElementById("lastUpdated").textContent = `Updated ${new Date().toLocaleTimeString()}`;
}

document.querySelectorAll(".tab").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));
document.getElementById("repoFilter").addEventListener("change", (e) => { state.repo = e.target.value; refreshAll().catch(console.error); });
document.getElementById("taskRiskFilter").addEventListener("change", renderKanban);
document.getElementById("taskSearch").addEventListener("input", (e) => { state.search = e.target.value; syncUrl(); renderKanban(); });
document.getElementById("showHooksToggle").addEventListener("change", (e) => { state.showHooks = e.target.checked; refreshAll().catch(console.error); });
document.getElementById("refreshBtn").addEventListener("click", () => refreshAll().catch(console.error));
document.getElementById("themeBtn").addEventListener("click", () => {
  const html = document.documentElement;
  const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
  html.setAttribute("data-theme", next);
  document.getElementById("themeBtn").textContent = next === "dark" ? "Light" : "Dark";
});
document.getElementById("drawerClose").addEventListener("click", () => {
  document.getElementById("drawer").classList.remove("open");
  document.getElementById("drawer").setAttribute("aria-hidden", "true");
});
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && document.activeElement?.tagName !== "INPUT") { e.preventDefault(); document.getElementById("taskSearch").focus(); }
  else if (e.key === "Escape") { document.getElementById("drawer").classList.remove("open"); }
});

restoreFromUrl();
refreshAll().catch((err) => { document.getElementById("lastUpdated").textContent = `Error: ${err.message}`; });
setInterval(() => { if (document.getElementById("autoRefresh").checked) refreshAll().catch(console.error); }, 15000);
