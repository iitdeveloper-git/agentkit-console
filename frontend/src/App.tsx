import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Bot,
  ExternalLink,
  FolderGit2,
  Kanban,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  Sun,
  Users,
} from "lucide-react";
import { apiGet, apiPost } from "./api";
import { AgentCard } from "./components/AgentCard";
import { formatRoleName, ModelBadge, RoleAvatar } from "./components/Avatars";
import {
  AgentDrawer,
  CeoRequestModal,
  TaskDrawer,
  TokensModal,
  WorkspaceDrawer,
} from "./components/DrawersAndModals";
import {
  EventItem,
  GitHubStatus,
  InboxItem,
  MeData,
  MistakeItem,
  OverviewData,
  PageId,
  ScorecardAgent,
  TaskItem,
} from "./types";

const NAV_ITEMS: { id: PageId; label: string; Icon: React.ComponentType<{ size?: number }> }[] = [
  { id: "overview", label: "Overview", Icon: LayoutDashboard },
  { id: "agents", label: "Agents", Icon: Users },
  { id: "tasks", label: "Tasks & Inbox", Icon: Kanban },
  { id: "quality", label: "Quality & Audits", Icon: ShieldAlert },
  { id: "activity", label: "Activity Log", Icon: Activity },
  { id: "projects", label: "Projects", Icon: FolderGit2 },
];

export function App() {
  const [page, setPage] = useState<PageId>("overview");
  const [theme, setTheme] = useState<"light" | "dark">(() =>
    localStorage.getItem("ak_theme") === "dark" ? "dark" : "light"
  );
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [live, setLive] = useState(true);
  const [selectedRepo, setSelectedRepo] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");

  const [me, setMe] = useState<MeData | null>(null);
  const [ghStatus, setGhStatus] = useState<GitHubStatus | null>(null);
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [inbox, setInbox] = useState<InboxItem[]>([]);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [mistakes, setMistakes] = useState<MistakeItem[]>([]);

  const [selectedAgent, setSelectedAgent] = useState<ScorecardAgent | null>(null);
  const [selectedTask, setSelectedTask] = useState<TaskItem | null>(null);
  const [ceoModalOpen, setCeoModalOpen] = useState(false);
  const [wsOpen, setWsOpen] = useState(false);
  const [tokensOpen, setTokensOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [eventAgentFilter, setEventAgentFilter] = useState("all");

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("ak_theme", theme);
  }, [theme]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const refreshAll = useCallback(async () => {
    const q = selectedRepo ? `?repo=${encodeURIComponent(selectedRepo)}` : "";
    const [ov, tk, inb, ev, mk, meRes, gh] = await Promise.all([
      apiGet<OverviewData>(`/api/overview${q}`).catch(() => null),
      apiGet<{ tasks: TaskItem[] }>(`/api/tasks${q}`).catch(() => ({ tasks: [] })),
      apiGet<{ items: InboxItem[] }>(`/api/inbox${q}`).catch(() => ({ items: [] })),
      apiGet<{ events: EventItem[] }>(`/api/events${q ? `${q}&limit=80` : "?limit=80"}`).catch(
        () => ({ events: [] })
      ),
      apiGet<{ mistakes: MistakeItem[] }>(`/api/mistakes${q}`).catch(() => ({ mistakes: [] })),
      apiGet<MeData>("/api/me").catch(() => null),
      apiGet<GitHubStatus>("/api/github/status").catch(() => null),
    ]);
    if (ov) setOverview(ov);
    setTasks(tk.tasks || []);
    setInbox(inb.items || []);
    setEvents(ev.events || []);
    setMistakes(mk.mistakes || ov?.mistakes || []);
    if (meRes) setMe(meRes);
    if (gh) setGhStatus(gh);
  }, [selectedRepo]);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    if (!live) return;
    const id = window.setInterval(refreshAll, 15000);
    return () => window.clearInterval(id);
  }, [live, refreshAll]);

  const scorecard = useMemo(() => overview?.scorecard || [], [overview]);
  const projects = useMemo(() => overview?.projects || [], [overview]);
  const filteredAgents = useMemo(() => {
    if (statusFilter === "all") return scorecard;
    return scorecard.filter((a) => a.status === statusFilter);
  }, [scorecard, statusFilter]);

  const statusCounts = useMemo(() => {
    const c = { working: 0, waiting: 0, blocked: 0, idle: 0, stale: 0 };
    for (const a of scorecard) {
      if (a.status in c) c[a.status as keyof typeof c] += 1;
    }
    return c;
  }, [scorecard]);

  const kpis = overview?.kpis;
  const searchResults = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return { agents: scorecard.slice(0, 4), tasks: tasks.slice(0, 5) };
    return {
      agents: scorecard.filter(
        (a) =>
          a.agent.toLowerCase().includes(q) ||
          (a.label || "").toLowerCase().includes(q)
      ),
      tasks: tasks.filter(
        (t) =>
          t.task_id.toLowerCase().includes(q) ||
          (t.title || "").toLowerCase().includes(q)
      ),
    };
  }, [searchQuery, scorecard, tasks]);

  const filteredEvents = useMemo(() => {
    if (eventAgentFilter === "all") return events;
    return events.filter((e) => e.agent === eventAgentFilter);
  }, [events, eventAgentFilter]);

  const mistakeCategories = useMemo(() => {
    const map = new Map<string, number>();
    for (const m of mistakes) {
      const cat = m.category || "uncategorized";
      map.set(cat, (map.get(cat) || 0) + 1);
    }
    return Array.from(map.entries()).sort((a, b) => b[1] - a[1]);
  }, [mistakes]);

  const waitingTasks = tasks.filter(
    (t) => t.status === "waiting-owner" || t.status === "review"
  );
  const inProgressTasks = tasks.filter((t) => t.status === "in-progress");
  const doneTasks = tasks.filter((t) => t.status === "done");

  return (
    <div className="app-shell">
      <aside className={`sidebar ${sidebarOpen ? "open" : ""}`}>
        <div className="brand-row">
          <div className="brand-logo mono">AK</div>
          <div>
            <div className="brand-title">AgentKit</div>
            <div className="brand-sub">Control Plane</div>
          </div>
        </div>

        <button
          type="button"
          className="ws-card"
          onClick={() => setWsOpen(true)}
        >
          <div className="ws-kicker mono">WORKSPACE</div>
          <div className="ws-name">
            {me?.active_org?.name || "IITDeveloper"} ·{" "}
            {me?.active_org?.role || "admin"}
          </div>
        </button>

        <nav className="nav-list">
          {NAV_ITEMS.map(({ id, label, Icon }) => {
            const count =
              id === "agents"
                ? scorecard.length
                : id === "tasks"
                  ? waitingTasks.length + inbox.filter((i) => i.status === "queued").length
                  : id === "projects"
                    ? projects.length
                    : null;
            return (
              <button
                key={id}
                type="button"
                className={`nav-btn ${page === id ? "active" : ""}`}
                onClick={() => {
                  setPage(id);
                  setSidebarOpen(false);
                }}
              >
                <span className="nav-btn-left">
                  <Icon size={16} />
                  <span>{label}</span>
                </span>
                {count !== null && <span className="pill mono">{count}</span>}
              </button>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-footer-title">● GitHub Approvals Active</div>
          <div className="sidebar-footer-sub">Read-only enforcement</div>
        </div>
      </aside>

      <main className="main-wrap">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="btn mobile-menu-btn"
              onClick={() => setSidebarOpen((v) => !v)}
            >
              <Menu size={16} />
            </button>
            <button
              type="button"
              className="search-btn"
              onClick={() => setSearchOpen(true)}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <Search size={14} /> Search tasks, agents, PRs...
              </span>
              <span className="pill mono">⌘K</span>
            </button>
          </div>

          <div className="topbar-actions">
            <select
              className="select-ctrl"
              value={selectedRepo}
              onChange={(e) => setSelectedRepo(e.target.value)}
            >
              <option value="">All Projects ({projects.length})</option>
              {projects.map((p) => (
                <option key={p.repo_id} value={p.repo_id}>
                  {p.product_name || p.display_name}
                </option>
              ))}
            </select>

            <button
              type="button"
              className={`btn ${live ? "pill-green" : ""}`}
              onClick={() => setLive((v) => !v)}
            >
              ● {live ? "Live 15s" : "Paused"}
            </button>

            <button type="button" className="btn" onClick={() => setTokensOpen(true)}>
              <KeyRound size={13} /> Tokens
            </button>

            <button
              type="button"
              className="btn"
              onClick={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
              title="Toggle Light / Dark"
            >
              {theme === "light" ? <Moon size={14} /> : <Sun size={14} />}
            </button>

            <button type="button" className="btn" onClick={refreshAll} title="Refresh">
              <RefreshCw size={14} />
            </button>

            {me?.authenticated && (
              <button
                type="button"
                className="btn"
                onClick={async () => {
                  await apiPost("/auth/logout");
                  window.location.reload();
                }}
              >
                <LogOut size={13} /> Logout
              </button>
            )}

            <button
              type="button"
              className="btn btn-primary"
              onClick={() => setCeoModalOpen(true)}
            >
              <Plus size={14} /> New CEO Request
            </button>
          </div>
        </header>

        {/* OVERVIEW PAGE */}
        {page === "overview" && (
          <>
            <section className="kpi-grid">
              <div className="kpi-card">
                <span className="kpi-label mono">TASKS DONE</span>
                <span className="kpi-value mono">{kpis?.tasks_done ?? doneTasks.length}</span>
                <div className="kpi-bar" style={{ background: "var(--accent)" }} />
                <span className="kpi-sub">
                  {kpis?.tasks_open ?? 0} open · {kpis?.needs_decision ?? waitingTasks.length} needs decision
                </span>
              </div>

              <div className="kpi-card">
                <span className="kpi-label mono">FIRST-PASS</span>
                <span className="kpi-value mono">
                  {kpis?.first_pass_pct !== null && kpis?.first_pass_pct !== undefined
                    ? `${kpis.first_pass_pct}%`
                    : "—"}
                </span>
                <div className="kpi-bar" style={{ background: "var(--amber)" }} />
                <span className="kpi-sub">Approved on 1st review</span>
              </div>

              <div className="kpi-card">
                <span className="kpi-label mono">TRACKING QUALITY</span>
                <span className="kpi-value mono">
                  {kpis?.attribution_post_fix_pct !== null &&
                  kpis?.attribution_post_fix_pct !== undefined
                    ? `${kpis.attribution_post_fix_pct}%`
                    : "—"}
                </span>
                <div className="kpi-bar" style={{ background: "var(--accent)" }} />
                <span className="kpi-sub">
                  Post-fix
                  {kpis?.attribution_pre_fix_pct !== undefined &&
                  kpis?.attribution_pre_fix_pct !== null
                    ? ` (${kpis.attribution_pre_fix_pct}% legacy)`
                    : ""}
                </span>
              </div>

              <div className="kpi-card">
                <span className="kpi-label mono">GUARDRAIL BLOCKS</span>
                <span className="kpi-value mono">{kpis?.guardrail_blocks ?? 0}</span>
                <div className="kpi-bar" style={{ background: "var(--rose)" }} />
                <span className="kpi-sub">
                  {kpis?.owner_actions ?? overview?.owner_summary?.total ?? 0} owner actions
                </span>
              </div>

              <div className="kpi-card">
                <span className="kpi-label mono">RUN COST (7D)</span>
                <span className="kpi-value mono">
                  {kpis?.total_cost_usd !== null && kpis?.total_cost_usd !== undefined
                    ? `$${kpis.total_cost_usd.toFixed(2)}`
                    : "no data"}
                </span>
                <div className="kpi-bar" style={{ background: "var(--secondary)" }} />
                <span className="kpi-sub">
                  {kpis?.recorded_runs ? `${kpis.recorded_runs} recorded runs` : "Claude + Gemini"}
                </span>
              </div>
            </section>

            <section className="panel">
              <div className="panel-header">
                <div>
                  <h2 className="panel-title">Agent Team</h2>
                  <p className="panel-sub">
                    Derived from live hooks &amp; task queues · Click any role for timeline &amp; coaching
                  </p>
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {(
                    [
                      ["all", `All (${scorecard.length})`, ""],
                      ["working", `${statusCounts.working} Working`, "pill-green"],
                      ["waiting", `${statusCounts.waiting} Waiting`, "pill-amber"],
                      ["blocked", `${statusCounts.blocked} Blocked`, "pill-rose"],
                      ["idle", `${statusCounts.idle} Idle`, ""],
                    ] as const
                  ).map(([key, label, cls]) => (
                    <button
                      key={key}
                      type="button"
                      className={`pill mono ${cls}`}
                      style={{
                        cursor: "pointer",
                        outline: statusFilter === key ? "2px solid var(--accent)" : "none",
                      }}
                      onClick={() => setStatusFilter(key)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>

              {filteredAgents.length === 0 ? (
                <div className="list-row" style={{ color: "var(--text-dim)" }}>
                  0 agents match this status filter.
                </div>
              ) : (
                <div className="agent-grid">
                  {filteredAgents.map((ag) => (
                    <AgentCard key={ag.agent} agent={ag} onSelect={setSelectedAgent} />
                  ))}
                </div>
              )}
            </section>

            <div className="split-2">
              <section className="panel">
                <div className="panel-header">
                  <h2 className="panel-title">Needs Your Decision &amp; Issues</h2>
                  <span className="pill pill-amber mono">
                    {(overview?.needs_attention || []).length} items
                  </span>
                </div>
                <div className="list-stack">
                  {(overview?.needs_attention || []).length === 0 ? (
                    <div className="list-row" style={{ color: "var(--text-dim)" }}>
                      Nothing waiting for your decision right now.
                    </div>
                  ) : (
                    (overview?.needs_attention || []).map((item) => (
                      <div key={item.id} className="list-row">
                        <div>
                          <div className="list-row-title">
                            {item.id} · {item.title}
                          </div>
                          <div className="list-row-sub">
                            {item.subtitle || item.repo || item.age_label || ""}
                          </div>
                        </div>
                        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                          <span
                            className={`pill mono ${
                              item.severity === "high" ? "pill-rose" : "pill-amber"
                            }`}
                          >
                            {item.kind}
                          </span>
                          {item.pr_url && (
                            <a
                              href={item.pr_url}
                              target="_blank"
                              rel="noreferrer"
                              className="btn btn-primary"
                              style={{ textDecoration: "none", height: 28, fontSize: 11 }}
                            >
                              Review PR <ExternalLink size={12} />
                            </a>
                          )}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </section>

              <section className="panel">
                <div className="panel-header">
                  <h2 className="panel-title">CEO Inbox Queue</h2>
                  <span className="pill pill-green mono">
                    {inbox.filter((i) => i.status === "queued").length} queued
                  </span>
                </div>
                <div className="list-stack">
                  {inbox.length === 0 ? (
                    <div className="list-row" style={{ color: "var(--text-dim)" }}>
                      No queued CEO requirements yet. Click &ldquo;+ New CEO Request&rdquo; to post one.
                    </div>
                  ) : (
                    inbox.slice(0, 4).map((item) => (
                      <div key={item.inbox_id} className="list-row">
                        <div>
                          <div className="list-row-title">{item.title}</div>
                          <div className="list-row-sub">
                            {item.repo_id} · {item.priority}
                            {item.claimed_by ? ` · ${item.claimed_by}` : ""}
                          </div>
                        </div>
                        <span
                          className={`pill mono ${
                            item.status === "queued" ? "pill-green" : "pill-sec"
                          }`}
                        >
                          {item.status}
                        </span>
                      </div>
                    ))
                  )}
                </div>
              </section>
            </div>
          </>
        )}

        {/* AGENTS PAGE */}
        {page === "agents" && (
          <>
            <section className="panel">
              <div className="panel-header">
                <div>
                  <h2 className="panel-title">All Agent Roles ({scorecard.length})</h2>
                  <p className="panel-sub">
                    Role avatars + model badges · Click any role to inspect coaching &amp; event timeline
                  </p>
                </div>
              </div>
              <div className="agent-grid">
                {scorecard.map((ag) => (
                  <AgentCard key={ag.agent} agent={ag} onSelect={setSelectedAgent} />
                ))}
              </div>
            </section>

            <section className="panel">
              <div className="panel-header">
                <div>
                  <h2 className="panel-title">System &amp; Runtime</h2>
                  <p className="panel-sub">
                    Automated hooks, loops, and orchestrator telemetry (excluded from agent scorecards)
                  </p>
                </div>
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {(overview?.system_agents || []).map((sa) => (
                  <span key={sa.agent} className="pill mono">
                    <Bot size={12} /> {sa.agent} · {sa.events} ev
                  </span>
                ))}
                <span className="pill pill-green mono">
                  Stale sessions: {overview?.stale_sessions ?? 0}
                </span>
              </div>
            </section>
          </>
        )}

        {/* TASKS & INBOX KANBAN PAGE */}
        {page === "tasks" && (
          <section className="kanban-grid">
            <div className="kanban-col">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>CEO Inbox</strong>
                <span className="pill pill-green mono">{inbox.length}</span>
              </div>
              {inbox.map((i) => (
                <div key={i.inbox_id} className="kanban-card">
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                      {i.repo_id}
                    </span>
                    <span className="pill pill-green mono">{i.status}</span>
                  </div>
                  <div style={{ fontWeight: 600 }}>{i.title}</div>
                  <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{i.priority}</div>
                </div>
              ))}
            </div>

            <div className="kanban-col">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>In Progress</strong>
                <span className="pill pill-sec mono">{inProgressTasks.length}</span>
              </div>
              {inProgressTasks.map((t) => (
                <button key={t.task_id} type="button" className="kanban-card" onClick={() => setSelectedTask(t)}>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>{t.task_id}</span>
                    <RoleAvatar role={t.owner_agent || "builder"} size="sm" />
                  </div>
                  <div style={{ fontWeight: 600 }}>{t.title || t.task_id}</div>
                  <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{t.product_name || t.repo}</div>
                </button>
              ))}
            </div>

            <div className="kanban-col">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>Needs Decision</strong>
                <span className="pill pill-amber mono">{waitingTasks.length}</span>
              </div>
              {waitingTasks.map((t) => (
                <button key={t.task_id} type="button" className="kanban-card" onClick={() => setSelectedTask(t)}>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>{t.task_id}</span>
                    <span className="pill pill-amber mono">{t.risk}</span>
                  </div>
                  <div style={{ fontWeight: 600 }}>{t.title || t.task_id}</div>
                  <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                    {t.pr_number ? `PR #${t.pr_number}` : t.repo}
                  </div>
                </button>
              ))}
            </div>

            <div className="kanban-col">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>Done</strong>
                <span className="pill mono">{doneTasks.length}</span>
              </div>
              {doneTasks.slice(0, 12).map((t) => (
                <button key={t.task_id} type="button" className="kanban-card" onClick={() => setSelectedTask(t)}>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>{t.task_id}</span>
                    <RoleAvatar role={t.owner_agent || "builder"} size="sm" />
                  </div>
                  <div style={{ fontWeight: 600 }}>{t.title || t.task_id}</div>
                  <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{t.product_name || t.repo}</div>
                </button>
              ))}
            </div>
          </section>
        )}

        {/* QUALITY & AUDITS PAGE */}
        {page === "quality" && (
          <div className="split-2">
            <section className="panel">
              <div className="panel-header">
                <h2 className="panel-title">Mistakes by Category ({mistakes.length})</h2>
              </div>
              <div className="list-stack">
                {mistakeCategories.length === 0 ? (
                  <div className="list-row" style={{ color: "var(--text-dim)" }}>
                    No mistakes recorded yet.
                  </div>
                ) : (
                  mistakeCategories.map(([cat, count]) => (
                    <div key={cat} className="list-row">
                      <span className="mono">{cat}</span>
                      <span className="pill pill-rose mono">{count}</span>
                    </div>
                  ))
                )}
              </div>
            </section>

            <section className="panel">
              <div className="panel-header">
                <h2 className="panel-title">CTO Tech Review &amp; Guardrails</h2>
              </div>
              <div className="list-stack">
                {(overview?.guardrail_breakdown || []).map((g) => (
                  <div key={g.rule} className="list-row">
                    <span className="mono">{g.rule}</span>
                    <div style={{ display: "flex", gap: 6 }}>
                      <span className="pill pill-rose mono">{g.blocks} blk</span>
                      <span className="pill pill-amber mono">{g.overrides} ovr</span>
                    </div>
                  </div>
                ))}
                {overview?.tech_review?.summary && (
                  <div className="list-row" style={{ background: "var(--am-bg)", borderColor: "var(--am-brd)" }}>
                    <span>{overview.tech_review.summary}</span>
                  </div>
                )}
              </div>
            </section>
          </div>
        )}

        {/* ACTIVITY LOG PAGE */}
        {page === "activity" && (
          <section className="panel">
            <div className="panel-header">
              <div>
                <h2 className="panel-title">Activity &amp; Owner Audit Log</h2>
                <p className="panel-sub">{filteredEvents.length} events shown</p>
              </div>
              <select
                className="select-ctrl"
                value={eventAgentFilter}
                onChange={(e) => setEventAgentFilter(e.target.value)}
              >
                <option value="all">All Roles</option>
                {Array.from(new Set(events.map((e) => e.agent))).map((ag) => (
                  <option key={ag} value={ag}>
                    {formatRoleName(ag)}
                  </option>
                ))}
              </select>
            </div>
            <div className="list-stack">
              {filteredEvents.map((ev) => (
                <div key={ev.event_id} className="list-row">
                  <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                    <RoleAvatar role={ev.agent} size="sm" />
                    <div>
                      <div className="list-row-title">
                        {ev.summary || ev.event_type}
                      </div>
                      <div className="list-row-sub mono">
                        {ev.ts?.slice(0, 19).replace("T", " ")} · {ev.repo} · {ev.task_id}
                      </div>
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                    {ev.model && <ModelBadge model={ev.model} />}
                    <span className="pill mono">{ev.event_type}</span>
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* PROJECTS PAGE */}
        {page === "projects" && (
          <section className="panel">
            <div className="panel-header">
              <div>
                <h2 className="panel-title">Connected Projects ({projects.length})</h2>
                <p className="panel-sub">GitHub sync status, setup profile &amp; workspace onboarding</p>
              </div>
              <button type="button" className="btn btn-primary" onClick={() => setWsOpen(true)}>
                <FolderGit2 size={14} /> Manage GitHub Sync
              </button>
            </div>
            <div className="agent-grid">
              {projects.map((p) => (
                <div key={p.repo_id} className="agent-card" style={{ cursor: "default" }}>
                  <div className="agent-card-top">
                    <strong style={{ fontSize: 15 }}>{p.product_name || p.display_name}</strong>
                    <span className={`pill mono ${p.github_repo_full_name ? "pill-green" : ""}`}>
                      {p.github_repo_full_name ? "● GitHub Synced" : "○ Manual"}
                    </span>
                  </div>
                  <div className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    {p.github_repo_full_name || p.repo_id}
                  </div>
                  <div className="agent-meta-row">
                    <span className="pill mono">Setup: {p.profile || "standard"}</span>
                    <span className="pill mono">
                      Sellable: {p.sellable_pct !== null && p.sellable_pct !== undefined ? `${p.sellable_pct}%` : "not set up"}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}
      </main>

      <AgentDrawer agent={selectedAgent} onClose={() => setSelectedAgent(null)} />
      <TaskDrawer task={selectedTask} onClose={() => setSelectedTask(null)} />
      <CeoRequestModal
        open={ceoModalOpen}
        projects={projects}
        onClose={() => setCeoModalOpen(false)}
        onCreated={refreshAll}
      />
      <WorkspaceDrawer
        open={wsOpen}
        ghStatus={ghStatus}
        onClose={() => setWsOpen(false)}
        onSynced={refreshAll}
      />
      <TokensModal open={tokensOpen} projects={projects} onClose={() => setTokensOpen(false)} />

      {searchOpen && (
        <div className="modal-backdrop" onClick={() => setSearchOpen(false)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <input
              autoFocus
              className="input-ctrl"
              placeholder="Jump to agent role or task..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
            <div className="list-stack" style={{ maxHeight: 300, overflowY: "auto" }}>
              {searchResults.agents.map((a) => (
                <button
                  key={a.agent}
                  type="button"
                  className="list-row"
                  style={{ cursor: "pointer", width: "100%", textAlign: "left" }}
                  onClick={() => {
                    setSelectedAgent(a);
                    setSearchOpen(false);
                  }}
                >
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                    <RoleAvatar role={a.agent} size="sm" status={a.status} />
                    {a.label || formatRoleName(a.agent)}
                  </span>
                  <span className="pill mono">{a.status}</span>
                </button>
              ))}
              {searchResults.tasks.map((t) => (
                <button
                  key={t.task_id}
                  type="button"
                  className="list-row"
                  style={{ cursor: "pointer", width: "100%", textAlign: "left" }}
                  onClick={() => {
                    setSelectedTask(t);
                    setSearchOpen(false);
                  }}
                >
                  <span className="mono">{t.task_id}</span>
                  <span>{t.title}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
