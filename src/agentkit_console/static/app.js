const state = {
  repo: "",
  roleFilter: "",
  stageFilter: "",
  mistakeCategoryFilter: "",
  activeTab: "ceo",
  showHooks: false,
  overview: null,
  tasks: [],
  scorecard: null,
  mistakes: [],
  events: [],
};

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
  "market-analyst": { name: "Market Analyst", icon: "📊", color: "#0ea5e9", grad: "linear-gradient(135deg,#0ea5e9,#0369a1)" },
  "sales-marketing": { name: "Sales & Marketing", icon: "📣", color: "#eab308", grad: "linear-gradient(135deg,#eab308,#ca8a04)" },
  deployer: { name: "Verifier / Deployer", icon: "🚀", color: "#10b981", grad: "linear-gradient(135deg,#10b981,#047857)" },
  verifier: { name: "Verifier", icon: "🚀", color: "#10b981", grad: "linear-gradient(135deg,#10b981,#047857)" },
  "git-hook": { name: "Git Hook", icon: "🪝", color: "#64748b", grad: "linear-gradient(135deg,#64748b,#475569)" },
  "run-loop": { name: "Run Loop", icon: "🔁", color: "#8b5cf6", grad: "linear-gradient(135deg,#8b5cf6,#6d28d9)" },
  "self-test": { name: "Self Test", icon: "✅", color: "#14b8a6", grad: "linear-gradient(135deg,#14b8a6,#0d9488)" },
  orchestrator: { name: "Orchestrator", icon: "🎛️", color: "#38bdf8", grad: "linear-gradient(135deg,#38bdf8,#0284c7)" },
  unknown: { name: "Unattributed", icon: "❔", color: "#94a3b8", grad: "linear-gradient(135deg,#94a3b8,#475569)" },
};

function agentInfo(role) {
  const key = String(role || "unknown").toLowerCase();
  if (AGENT_META[key]) return { key, ...AGENT_META[key] };
  return {
    key,
    name: role || "Unknown",
    icon: "🤖",
    color: "#38bdf8",
    grad: "linear-gradient(135deg,#38bdf8,#4f46e5)",
  };
}

function agentBadgeHtml(role) {
  if (!role || role === "unassigned" || role === "—") return `<span class="muted">${esc(role || "—")}</span>`;
  const a = agentInfo(role);
  return `<span class="agent-chip"><span class="avatar-circle-sm" style="background:${a.grad}">${a.icon}</span><span>${esc(a.name)}</span></span>`;
}

const esc = (s) =>
  String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

function badgeClass(val) {
  const v = String(val || "").toLowerCase();
  if (["done", "approved", "met", "ok", "low"].includes(v)) return "badge-ok";
  if (["waiting-owner", "waiting-review", "review", "medium", "med", "partial", "pending"].includes(v)) return "badge-warn";
  if (["high", "critical", "not_met", "blocked", "changes_requested"].includes(v)) return "badge-bad";
  return "badge-info";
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
      const txt = line.replace(/^#{1,3}\s+/, "");
      out.push(`<h3>${txt}</h3>`);
    } else if (/^\s*-\s+\[(x| )\]\s+/i.test(raw)) {
      if (!inList) { out.push("<ul>"); inList = true; }
      const checked = /^\s*-\s+\[x\]/i.test(raw);
      const body = line.replace(/^\s*-\s+\[(x| )\]\s+/i, "");
      out.push(`<li>${checked ? "✅" : "⬜"} ${body}</li>`);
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

function showTooltip(evt, html) {
  const tt = document.getElementById("chartTooltip");
  tt.innerHTML = html;
  tt.classList.remove("hidden");
  tt.style.left = `${Math.min(window.innerWidth - 220, evt.clientX + 14)}px`;
  tt.style.top = `${Math.max(12, evt.clientY - 28)}px`;
}

function hideTooltip() {
  document.getElementById("chartTooltip").classList.add("hidden");
}

function renderActiveFilters() {
  const bar = document.getElementById("activeFiltersBar");
  const pills = [];
  if (state.repo) pills.push(`<button class="filter-tag" data-clear="repo">Repo: ${esc(state.repo)} ×</button>`);
  if (state.roleFilter) pills.push(`<button class="filter-tag" data-clear="role">Role: ${esc(state.roleFilter)} ×</button>`);
  if (state.stageFilter) pills.push(`<button class="filter-tag" data-clear="stage">Stage: ${esc(state.stageFilter)} ×</button>`);
  if (state.mistakeCategoryFilter) pills.push(`<button class="filter-tag" data-clear="cat">Category: ${esc(state.mistakeCategoryFilter)} ×</button>`);
  bar.innerHTML = pills.join("");
  bar.querySelectorAll("[data-clear]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.clear;
      if (k === "repo") { state.repo = ""; document.getElementById("repoFilter").value = ""; refreshAll().catch(console.error); return; }
      if (k === "role") state.roleFilter = "";
      if (k === "stage") { state.stageFilter = ""; document.getElementById("taskStatusFilter").value = ""; }
      if (k === "cat") state.mistakeCategoryFilter = "";
      rerenderInteractive();
    });
  });
  document.getElementById("clearRoleFilterBtn").classList.toggle("hidden", !state.roleFilter);
  document.getElementById("clearCatFilterBtn").classList.toggle("hidden", !state.mistakeCategoryFilter);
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

function renderPipelineFlow(stages) {
  const colors = {
    backlog: "#64748b",
    "in-progress": "#38bdf8",
    review: "#a78bfa",
    "waiting-review": "#f59e0b",
    "waiting-owner": "#fb923c",
    done: "#22c55e",
  };
  const total = Math.max(1, (stages || []).reduce((s, x) => s + x.count, 0));
  const el = document.getElementById("pipelineFlow");
  el.innerHTML = (stages || [])
    .map((s) => {
      const pct = Math.round((s.count * 100) / total);
      const selected = state.stageFilter === s.stage ? "selected" : "";
      const col = colors[s.stage] || "#38bdf8";
      return `
      <button class="stage-node ${selected}" data-stage="${esc(s.stage)}">
        <div class="stage-top">
          <span class="stage-name">${esc(s.stage)}</span>
          <span class="muted">${pct}%</span>
        </div>
        <div class="stage-count" style="color:${col}">${esc(s.count)}</div>
        <div class="stage-bar"><div class="stage-bar-fill" style="width:${pct}%;background:${col}"></div></div>
      </button>`;
    })
    .join("");
  el.querySelectorAll("[data-stage]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const st = btn.dataset.stage;
      state.stageFilter = state.stageFilter === st ? "" : st;
      document.getElementById("taskStatusFilter").value = state.stageFilter;
      rerenderInteractive();
    });
  });
}

function renderOrgFlow(roleNodes) {
  const byRole = Object.fromEntries((roleNodes || []).map((r) => [r.role, r]));
  const rosterKeys = Array.from(
    new Set([
      "owner", "cto", "product-manager", "manager", "architect", "builder",
      "reviewer", "tester", "security", "ui-ux-designer", "docs-writer",
      "market-analyst", "sales-marketing", "deployer", "orchestrator",
      "git-hook", "run-loop", "self-test", "unknown",
      ...(roleNodes || []).map((r) => r.role),
    ])
  ).filter((r) => r !== "verifier" || byRole.verifier);

  const rosterEl = document.getElementById("agentRosterStrip");
  rosterEl.innerHTML = rosterKeys
    .map((roleKey) => {
      const a = agentInfo(roleKey);
      const m = byRole[roleKey] || { events: 0, blocks: 0, mistakes: 0 };
      const sel = state.roleFilter === roleKey ? "selected" : "";
      return `
      <button class="avatar-card ${sel}" data-role="${esc(roleKey)}">
        <span class="avatar-circle" style="background:${a.grad}">${a.icon}</span>
        <span class="avatar-meta">
          <div class="avatar-name">${esc(a.name)}</div>
          <div class="avatar-stats">${m.events} ev · ${m.mistakes} err · ${m.blocks} blk</div>
        </span>
      </button>`;
    })
    .join("");
  rosterEl.querySelectorAll("[data-role]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const r = btn.dataset.role;
      state.roleFilter = state.roleFilter === r ? "" : r;
      rerenderInteractive();
    });
  });

  const layout = [
    { role: "owner", x: 245, y: 10 },
    { role: "cto", x: 90, y: 92 },
    { role: "product-manager", x: 245, y: 92 },
    { role: "manager", x: 400, y: 92 },
    { role: "architect", x: 14, y: 184 },
    { role: "builder", x: 130, y: 184 },
    { role: "reviewer", x: 246, y: 184 },
    { role: "tester", x: 362, y: 184 },
    { role: "security", x: 478, y: 184 },
    { role: "deployer", x: 72, y: 270 },
    { role: "docs-writer", x: 190, y: 270 },
    { role: "orchestrator", x: 308, y: 270 },
    { role: "unknown", x: 426, y: 270 },
  ];
  const edges = [
    ["owner", "cto"], ["owner", "product-manager"], ["owner", "manager"],
    ["cto", "architect"], ["cto", "security"], ["cto", "reviewer"],
    ["product-manager", "reviewer"], ["product-manager", "docs-writer"],
    ["manager", "builder"], ["manager", "tester"], ["manager", "deployer"],
    ["orchestrator", "builder"], ["orchestrator", "reviewer"],
  ];
  const pos = Object.fromEntries(layout.map((n) => [n.role, n]));
  const W = 598, H = 340, NW = 108, NH = 56;

  const edgesSvg = edges
    .map(([a, b]) => {
      const p1 = pos[a], p2 = pos[b];
      if (!p1 || !p2) return "";
      const x1 = p1.x + NW / 2, y1 = p1.y + NH / 2;
      const x2 = p2.x + NW / 2, y2 = p2.y + NH / 2;
      return `<path d="M ${x1} ${y1} C ${x1} ${(y1 + y2) / 2}, ${x2} ${(y1 + y2) / 2}, ${x2} ${y2}" fill="none" stroke="rgba(148,163,184,0.32)" stroke-width="1.6" stroke-dasharray="4 3"/>`;
    })
    .join("");

  const nodesSvg = layout
    .map((n) => {
      const a = agentInfo(n.role);
      const m = byRole[n.role] || { events: 0, blocks: 0, mistakes: 0 };
      const stroke = m.mistakes > 0 ? "#ef4444" : m.blocks > 0 ? "#f59e0b" : m.events > 0 ? "#22c55e" : "rgba(148,163,184,0.35)";
      const sel = state.roleFilter === n.role ? "selected" : "";
    const shortLbl = {
      "product-manager": "PM",
      deployer: "Verifier",
      "docs-writer": "Docs",
      unknown: "Unknown",
    }[n.role] || a.name.slice(0, 12);
    return `
      <g class="org-node ${sel}" data-role="${esc(n.role)}">
        <rect x="${n.x}" y="${n.y}" width="${NW}" height="${NH}" rx="11" fill="var(--panel-solid)" stroke="${stroke}" stroke-width="1.6"/>
        <circle cx="${n.x + 17}" cy="${n.y + 20}" r="10" fill="${a.color}" fill-opacity="0.24" stroke="${a.color}" stroke-width="1"/>
        <text x="${n.x + 17}" y="${n.y + 24}" text-anchor="middle" font-size="11">${a.icon}</text>
        <text x="${n.x + 32}" y="${n.y + 23}" fill="var(--text)" font-size="10.5" font-weight="700">${esc(shortLbl)}</text>
        <text x="${n.x + NW / 2}" y="${n.y + 44}" text-anchor="middle" fill="var(--muted)" font-size="9.5">${m.events} ev · ${m.mistakes} err</text>
      </g>`;
    })
    .join("");

  const wrap = document.getElementById("orgFlowContainer");
  wrap.innerHTML = `<svg viewBox="0 0 ${W} ${H}">${edgesSvg}${nodesSvg}</svg>`;
  wrap.querySelectorAll("[data-role]").forEach((g) => {
    g.addEventListener("click", () => {
      const r = g.dataset.role;
      state.roleFilter = state.roleFilter === r ? "" : r;
      rerenderInteractive();
    });
  });
}

function renderTimelineChart(timeline) {
  const wrap = document.getElementById("timelineChart");
  if (!timeline || !timeline.length) {
    wrap.innerHTML = `<p class="muted">No timeline buckets yet.</p>`;
    return;
  }
  const W = 580, H = 260, PAD_L = 36, PAD_B = 42, PAD_T = 16, PAD_R = 14;
  const chartW = W - PAD_L - PAD_R;
  const chartH = H - PAD_T - PAD_B;
  const maxVal = Math.max(1, ...timeline.map((b) => b.actions + b.blocks + b.mistakes));
  const step = chartW / timeline.length;
  const bw = Math.max(10, Math.min(26, step * 0.62));

  const grid = [0, 0.5, 1].map((frac) => {
    const y = PAD_T + chartH * (1 - frac);
    const val = Math.round(maxVal * frac);
    return `
      <line x1="${PAD_L}" y1="${y}" x2="${W - PAD_R}" y2="${y}" stroke="rgba(148,163,184,0.16)" stroke-dasharray="3 3"/>
      <text x="${PAD_L - 6}" y="${y + 4}" text-anchor="end" fill="var(--muted)" font-size="10">${val}</text>`;
  }).join("");

  const linePts = [];
  const bars = timeline
    .map((b, idx) => {
      const cx = PAD_L + step * idx + step / 2;
      const x = cx - bw / 2;
      const hAct = (b.actions / maxVal) * chartH;
      const hBlk = (b.blocks / maxVal) * chartH;
      const hMst = (b.mistakes / maxVal) * chartH;
      const yAct = PAD_T + chartH - hAct;
      const yBlk = yAct - hBlk;
      const yMst = yBlk - hMst;
      linePts.push(`${cx},${yMst}`);
      const showLbl = idx % Math.max(1, Math.ceil(timeline.length / 6)) === 0;
      return `
      <g class="tbar" data-idx="${idx}" style="cursor:pointer">
        <rect x="${x}" y="${yAct}" width="${bw}" height="${hAct}" rx="3" fill="#38bdf8"/>
        <rect x="${x}" y="${yBlk}" width="${bw}" height="${hBlk}" rx="2" fill="#f59e0b"/>
        <rect x="${x}" y="${yMst}" width="${bw}" height="${hMst}" rx="2" fill="#ef4444"/>
        ${showLbl ? `<text x="${cx}" y="${H - 16}" text-anchor="middle" fill="var(--muted)" font-size="9.5">${esc(b.bucket.slice(6))}</text>` : ""}
      </g>`;
    })
    .join("");

  const trend = linePts.length > 1
    ? `<polyline fill="none" stroke="#818cf8" stroke-width="1.8" stroke-opacity="0.7" points="${linePts.join(" ")}"/>`
    : "";

  wrap.innerHTML = `<svg viewBox="0 0 ${W} ${H}">${grid}${bars}${trend}</svg>`;
  wrap.querySelectorAll(".tbar").forEach((g) => {
    g.addEventListener("mousemove", (evt) => {
      const b = timeline[Number(g.dataset.idx)];
      if (!b) return;
      showTooltip(
        evt,
        `<b>${esc(b.bucket)}</b><br/>Actions: ${b.actions}<br/>Hook telemetry: ${b.hooks}<br/>Blocks: ${b.blocks}<br/>Mistakes: ${b.mistakes}`
      );
    });
    g.addEventListener("mouseleave", hideTooltip);
  });
}

function radialSvg(pct, color, size = 64) {
  const r = (size - 10) / 2;
  const c = 2 * Math.PI * r;
  const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
  const offset = c * (1 - clamped / 100);
  return `
    <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
      <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="var(--border)" stroke-width="6"/>
      <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="${color}" stroke-width="6"
        stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}"
        transform="rotate(-90 ${size / 2} ${size / 2})"/>
      <text x="${size / 2}" y="${size / 2 + 4}" text-anchor="middle" fill="var(--text)" font-size="12" font-weight="800">${Math.round(clamped)}%</text>
    </svg>`;
}

function renderRepos(repos) {
  const sel = document.getElementById("repoFilter");
  const cur = state.repo;
  sel.innerHTML = `<option value="">All Repos (${repos.length})</option>` +
    repos.map((r) => `<option value="${esc(r.repo_id)}">${esc(r.name)}</option>`).join("");
  if (cur && repos.some((r) => r.repo_id === cur)) sel.value = cur;

  const cards = document.getElementById("repoCards");
  cards.innerHTML = repos
    .map((r) => {
      const q = r.queue_counts || {};
      const selected = state.repo === r.repo_id ? "selected" : "";
      const dbPill = r.has_state_db ? "state.db (mode=ro)" : "JSONL / Markdown";
      return `
      <div class="repo-card ${selected}" data-repo-card="${esc(r.repo_id)}">
        <div class="repo-card-row">
          <div>
            <div class="repo-name">${esc(r.name)}</div>
            <div class="repo-path mono">${esc(r.path)}</div>
            <span class="badge badge-info">profile: ${esc(r.profile)}</span>
            <span class="pill">${esc(dbPill)}</span>
          </div>
          <div title="Sellable readiness ${esc(r.sellable_done)}/${esc(r.sellable_total)}">
            ${radialSvg(r.sellable_pct, r.sellable_pct >= 80 ? "#22c55e" : "#38bdf8", 68)}
          </div>
        </div>
        <div class="pill-row">
          <span class="pill">events: ${esc(r.total_events)}</span>
          <span class="pill">role attr: ${esc(r.role_attributed_pct)}%</span>
          <span class="pill">open: ${esc(r.open_tasks_count)}</span>
          <span class="pill">waiting-owner: ${esc(q["waiting-owner"] || 0)}</span>
          <span class="pill">done: ${esc(q.done || 0)}</span>
        </div>
      </div>`;
    })
    .join("");

  cards.querySelectorAll("[data-repo-card]").forEach((card) => {
    card.addEventListener("click", () => {
      const rid = card.dataset.repoCard;
      state.repo = state.repo === rid ? "" : rid;
      document.getElementById("repoFilter").value = state.repo;
      refreshAll().catch(console.error);
    });
  });
}

function renderTasks() {
  const st = state.stageFilter || document.getElementById("taskStatusFilter").value;
  const rk = document.getElementById("taskRiskFilter").value;
  const q = document.getElementById("taskSearch").value.trim().toLowerCase();
  const rows = state.tasks.filter((t) => {
    if (st && t.status !== st) return false;
    if (rk && t.risk.toLowerCase() !== rk) return false;
    if (state.roleFilter && (t.owner_agent || "").toLowerCase() !== state.roleFilter.toLowerCase()) return false;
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
        <td><b>${esc(t.repo)}</b></td>
        <td><b>${esc(t.task_id)}</b><div class="muted">${esc(t.title.replace(/^[A-Z]+-\S+\s*:?\s*/i, "").slice(0, 68))}</div></td>
        <td><span class="badge ${badgeClass(t.status)}">${esc(t.status)}</span></td>
        <td><span class="badge ${badgeClass(t.risk)}">${esc(t.risk)}</span></td>
        <td>${agentBadgeHtml(t.owner_agent || "—")}<div class="muted">${esc(t.claimed_by)}</div></td>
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

function renderCto(sc, mistakes, charts) {
  document.getElementById("alertsBanner").innerHTML = (sc.alerts || [])
    .map((a) => `<div class="alert-item">${esc(a.message)}</div>`)
    .join("");

  const rolePct = sc.overview.role_attributed_pct || 0;
  const actTaskPct = sc.overview.action_task_attributed_pct || 0;
  document.getElementById("attributionBadge").textContent = `${sc.overview.total_events} events`;
  document.getElementById("attributionGauges").innerHTML = `
    <div class="gauge-card">
      ${radialSvg(rolePct, rolePct >= 95 ? "#22c55e" : rolePct >= 60 ? "#f59e0b" : "#ef4444", 92)}
      <div class="gauge-label">All Events Role Attributed</div>
    </div>
    <div class="gauge-card">
      ${radialSvg(actTaskPct, actTaskPct >= 95 ? "#22c55e" : actTaskPct >= 60 ? "#f59e0b" : "#ef4444", 92)}
      <div class="gauge-label">Action Events Task Attributed</div>
    </div>`;

  const cats = (charts && charts.mistake_categories) || [];
  const maxCat = Math.max(1, ...cats.map((c) => c.count));
  const mChart = document.getElementById("mistakeChart");
  mChart.innerHTML = cats.length
    ? cats
        .map((c) => {
          const w = Math.round((c.count * 100) / maxCat);
          const sel = state.mistakeCategoryFilter === c.category ? "selected" : "";
          return `
          <div class="bar-row ${sel}" data-cat="${esc(c.category)}">
            <div class="bar-meta">
              <b>${esc(c.category)}</b>
              <span class="muted">${c.count} total · ${c.high_critical} high/crit</span>
            </div>
            <div class="bar-track"><div class="bar-fill" style="width:${w}%"></div></div>
          </div>`;
        })
        .join("")
    : `<p class="muted">Zero mistakes recorded.</p>`;

  mChart.querySelectorAll("[data-cat]").forEach((row) => {
    row.addEventListener("click", () => {
      const cat = row.dataset.cat;
      state.mistakeCategoryFilter = state.mistakeCategoryFilter === cat ? "" : cat;
      rerenderInteractive();
    });
  });

  const scRows = (sc.scorecard || []).filter((r) => !state.roleFilter || r.agent === state.roleFilter);
  document.getElementById("scorecardBody").innerHTML = scRows
    .map(
      (r) => `
      <tr>
        <td>${agentBadgeHtml(r.agent)}</td>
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
    .join("") || `<tr><td colspan="10" class="muted">No scorecard rows match.</td></tr>`;

  const mRows = mistakes.filter((m) => {
    if (state.mistakeCategoryFilter && m.category !== state.mistakeCategoryFilter) return false;
    if (state.roleFilter && m.agent !== state.roleFilter) return false;
    return true;
  });
  document.getElementById("mistakesBody").innerHTML = mRows
    .map(
      (m) => `
      <tr>
        <td class="mono">${esc(m.ts.slice(0, 19))}</td>
        <td>${esc(m.repo)}</td>
        <td><b>${esc(m.task_id)}</b></td>
        <td>${agentBadgeHtml(m.agent)} <span class="muted">(${esc(m.model)})</span></td>
        <td><span class="badge badge-info">${esc(m.category)}</span></td>
        <td><span class="badge ${badgeClass(m.severity)}">${esc(m.severity)}</span></td>
        <td>${esc(m.caught_by)}</td>
        <td><div>${esc(m.description)}</div><div class="muted">Check: ${esc(m.check_added)}</div></td>
      </tr>`
    )
    .join("") || `<tr><td colspan="8" class="muted">Zero matching mistakes.</td></tr>`;

  document.getElementById("blocksBody").innerHTML = (sc.guardrail_blocks || [])
    .slice(0, 50)
    .map((b) => `<tr><td class="mono">${esc(b.ts.slice(0, 19))}</td><td>${esc(b.repo)}</td><td>${agentBadgeHtml(b.agent)}</td><td>${esc(b.summary)}</td></tr>`)
    .join("") || `<tr><td colspan="4" class="muted">No guardrail blocks.</td></tr>`;

  document.getElementById("overridesBody").innerHTML = (sc.enforcement_overrides || [])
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

  const filteredEvents = events.filter((e) => !state.roleFilter || e.agent === state.roleFilter);
  document.getElementById("eventsCountBadge").textContent = `${filteredEvents.length} shown`;
  document.getElementById("eventsBody").innerHTML = filteredEvents
    .map(
      (e) => `
      <tr>
        <td class="mono">${esc(e.ts.slice(0, 19))}</td>
        <td>${esc(e.repo)}</td>
        <td>${agentBadgeHtml(e.agent)} <span class="muted">(${esc(e.model || "—")})</span></td>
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
      discHtml = `<h4>Discussion (${esc(task.discussion_name)})</h4><div class="md-box">${renderMarkdownSafe(d.content)}</div>`;
    } catch {
      discHtml = `<p class="muted">Unable to load discussion file.</p>`;
    }
  }
  document.getElementById("drawerBody").innerHTML = `
    <div class="md-box">
      <div><b>Expected outcome:</b> ${esc(task.expected_outcome || "—")}</div>
      <div style="margin-top:6px"><b>Outcome result:</b> <span class="badge ${badgeClass(task.outcome_result)}">${esc(task.outcome_result)}</span></div>
    </div>
    <h4>Task Brief</h4>
    <div class="md-box">${renderMarkdownSafe(task.body)}</div>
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
    document.getElementById("drawerBody").innerHTML = `<div class="md-box">${renderMarkdownSafe(d.content)}</div>`;
  } catch {
    document.getElementById("drawerBody").innerHTML = `<p class="muted">Failed to load discussion.</p>`;
  }
  dr.classList.add("open");
  dr.setAttribute("aria-hidden", "false");
}

function rerenderInteractive() {
  if (!state.overview || !state.scorecard) return;
  renderActiveFilters();
  renderPipelineFlow(state.overview.charts.pipeline_stages);
  renderOrgFlow(state.overview.charts.role_nodes);
  renderTimelineChart(state.overview.charts.timeline);
  renderTasks();
  renderCto(state.scorecard, state.mistakes, state.overview.charts);
  renderActivity(state.overview.repos || [], state.events);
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

  renderKpis(ov.overview);
  renderRepos(ov.repos || []);
  rerenderInteractive();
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
document.getElementById("taskStatusFilter").addEventListener("change", (e) => {
  state.stageFilter = e.target.value;
  rerenderInteractive();
});
document.getElementById("taskRiskFilter").addEventListener("change", renderTasks);
document.getElementById("taskSearch").addEventListener("input", renderTasks);
document.getElementById("clearRoleFilterBtn").addEventListener("click", () => { state.roleFilter = ""; rerenderInteractive(); });
document.getElementById("clearCatFilterBtn").addEventListener("click", () => { state.mistakeCategoryFilter = ""; rerenderInteractive(); });
document.getElementById("showHooksToggle").addEventListener("change", (e) => {
  state.showHooks = e.target.checked;
  refreshAll().catch(console.error);
});
document.getElementById("refreshBtn").addEventListener("click", () => refreshAll().catch(console.error));
document.getElementById("themeBtn").addEventListener("click", () => {
  const html = document.documentElement;
  const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
  html.setAttribute("data-theme", next);
  document.getElementById("themeBtn").textContent = next === "dark" ? "Light" : "Dark";
});
document.getElementById("drawerClose").addEventListener("click", () => {
  const dr = document.getElementById("drawer");
  dr.classList.remove("open");
  dr.setAttribute("aria-hidden", "true");
});
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && document.activeElement?.tagName !== "INPUT") {
    e.preventDefault();
    document.getElementById("taskSearch").focus();
  } else if (e.key === "Escape") {
    const dr = document.getElementById("drawer");
    dr.classList.remove("open");
    dr.setAttribute("aria-hidden", "true");
  }
});

refreshAll().catch((err) => {
  document.getElementById("lastUpdated").textContent = `Error: ${err.message}`;
});
setInterval(() => {
  if (document.getElementById("autoRefresh").checked) {
    refreshAll().catch(console.error);
  }
}, 15000);
