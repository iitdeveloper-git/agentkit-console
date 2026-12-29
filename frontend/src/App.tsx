import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Bell,
  Bot,
  ExternalLink,
  FolderGit2,
  Info,
  Kanban,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  Sun,
  Users,
  X,
} from "lucide-react";
import { apiGet, apiPost } from "./api";
import { formatRoleName, ModelBadge, RoleAvatar } from "./components/Avatars";
import { AgentFlowPipeline, AnalyticsBento } from "./components/PipelineAndCharts";
import {
  AgentDrawer,
  CeoRequestModal,
  InboxDrawer,
  TaskDrawer,
  TokensModal,
  WorkspaceDrawer,
} from "./components/DrawersAndModals";
import {
  EventItem,
  GitHubStatus,
  HQOverview,
  InboxItem,
  MeData,
  MistakeItem,
  OverviewData,
  PageId,
  ScorecardAgent,
  ScorecardResponse,
  TaskItem,
} from "./types";

const NAV_ITEMS: { id: PageId; label: string; Icon: React.ComponentType<{ size?: number }> }[] = [
  { id: "overview", label: "Overview", Icon: LayoutDashboard },
  { id: "agents", label: "Agents", Icon: Users },
  { id: "tasks", label: "Tasks & Inbox", Icon: Kanban },
  { id: "quality", label: "Quality & Audits", Icon: ShieldAlert },
  { id: "activity", label: "Activity Log", Icon: Activity },
  { id: "projects", label: "Projects", Icon: FolderGit2 },
  { id: "hq", label: "HQ & Schedules", Icon: Bot },
];

export function App() {
  const [page, setPage] = useState<PageId>("overview");
  const [theme, setTheme] = useState<"light" | "dark">(() =>
    localStorage.getItem("ak_theme") === "dark" ? "dark" : "light"
  );
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(
    () => localStorage.getItem("ak_sidebar_collapsed") === "1"
  );
  const [loading, setLoading] = useState(true);
  const [toastMsg, setToastMsg] = useState("");
  const [live, setLive] = useState(true);
  const [selectedRepo, setSelectedRepo] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");

  const [me, setMe] = useState<MeData | null>(null);
  const [ghStatus, setGhStatus] = useState<GitHubStatus | null>(null);
  const [hqOverview, setHqOverview] = useState<HQOverview | null>(null);
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [scorecardData, setScorecardData] = useState<ScorecardResponse | null>(null);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [inbox, setInbox] = useState<InboxItem[]>([]);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [mistakes, setMistakes] = useState<MistakeItem[]>([]);

  const [selectedAgent, setSelectedAgent] = useState<ScorecardAgent | null>(null);
  const [selectedTask, setSelectedTask] = useState<TaskItem | null>(null);
  const [selectedInbox, setSelectedInbox] = useState<InboxItem | null>(null);
  const [ceoModalOpen, setCeoModalOpen] = useState(false);
  const [wsOpen, setWsOpen] = useState(false);
  const [tokensOpen, setTokensOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [eventAgentFilter, setEventAgentFilter] = useState("all");
  const [eventTypeFilter, setEventTypeFilter] = useState("all");
  const [eventModelFilter, setEventModelFilter] = useState("all");
  const [eventQuery, setEventQuery] = useState("");
  const [includeHooks, setIncludeHooks] = useState(false);
  const [eventPage, setEventPage] = useState(1);
  const [eventPageSize, setEventPageSize] = useState(25);
  const [donePage, setDonePage] = useState(1);
  const donePageSize = 8;
  const [mistakeCatFilter, setMistakeCatFilter] = useState("all");
  const [noteType, setNoteType] = useState<"coaching" | "tech-review" | "discussion">("coaching");
  const [noteKey, setNoteKey] = useState("builder");
  const [noteContent, setNoteContent] = useState("");
  const [noteError, setNoteError] = useState("");

  useEffect(() => {
    localStorage.setItem("ak_sidebar_collapsed", sidebarCollapsed ? "1" : "0");
  }, [sidebarCollapsed]);

  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
    window.setTimeout(() => setToastMsg((cur) => (cur === msg ? "" : cur)), 3500);
  }, []);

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
    const evParams = new URLSearchParams({ limit: "1000" });
    if (selectedRepo) evParams.set("repo", selectedRepo);
    if (includeHooks) evParams.set("include_hooks", "true");
    const [ov, sc, tk, inb, ev, mk, meRes, gh, hq] = await Promise.all([
      apiGet<OverviewData>(`/api/overview${q}`).catch(() => null),
      apiGet<ScorecardResponse>(`/api/scorecard${q}`).catch(() => null),
      apiGet<{ tasks: TaskItem[] }>(`/api/tasks${q}`).catch(() => ({ tasks: [] })),
      apiGet<{ items: InboxItem[] }>(`/api/inbox${q}`).catch(() => ({ items: [] })),
      apiGet<{ events: EventItem[] }>(`/api/events?${evParams.toString()}`).catch(
        () => ({ events: [] })
      ),
      apiGet<{ mistakes: MistakeItem[] }>(`/api/mistakes${q}`).catch(() => ({ mistakes: [] })),
      apiGet<MeData>("/api/me").catch(() => null),
      apiGet<GitHubStatus>("/api/github/status").catch(() => null),
      apiGet<HQOverview>("/api/hq").catch(() => null),
    ]);
    if (ov) setOverview(ov);
    if (sc) setScorecardData(sc);
    setTasks(tk.tasks || []);
    setInbox(inb.items || []);
    setEvents(ev.events || []);
    setMistakes(mk.mistakes || []);
    if (meRes) setMe(meRes);
    if (gh) setGhStatus(gh);
    setHqOverview(hq);
    setLoading(false);
  }, [selectedRepo, includeHooks]);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    if (!live) return;
    const id = window.setInterval(refreshAll, 15000);
    return () => window.clearInterval(id);
  }, [live, refreshAll]);

  const scorecard = useMemo(() => scorecardData?.scorecard || [], [scorecardData]);
  const projects = useMemo(() => overview?.repos || [], [overview]);

  const statusCounts = useMemo(() => {
    const c = { working: 0, waiting: 0, blocked: 0, idle: 0, stale: 0 };
    for (const a of scorecard) {
      if (a.status in c) c[a.status as keyof typeof c] += 1;
    }
    return c;
  }, [scorecard]);

  const kpis = overview?.overview;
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
    const q = eventQuery.trim().toLowerCase();
    return events.filter((e) => {
      if (eventAgentFilter !== "all" && e.agent !== eventAgentFilter) return false;
      if (eventTypeFilter !== "all" && e.event_type !== eventTypeFilter) return false;
      if (eventModelFilter !== "all" && (e.model || "unrecorded") !== eventModelFilter) return false;
      if (q) {
        const hay = `${e.task_id || ""} ${e.summary || ""} ${e.repo || ""} ${e.event_type || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [events, eventAgentFilter, eventTypeFilter, eventModelFilter, eventQuery]);

  const totalEventPages = Math.max(1, Math.ceil(filteredEvents.length / eventPageSize));
  const safeEventPage = Math.min(eventPage, totalEventPages);
  const pagedEvents = useMemo(() => {
    const start = (safeEventPage - 1) * eventPageSize;
    return filteredEvents.slice(start, start + eventPageSize);
  }, [filteredEvents, safeEventPage, eventPageSize]);

  useEffect(() => {
    setEventPage(1);
  }, [eventAgentFilter, eventTypeFilter, eventModelFilter, eventQuery, eventPageSize, includeHooks]);

  const mistakeCategories = useMemo(() => {
    const map = new Map<string, number>();
    for (const m of mistakes) {
      const cat = m.category || "uncategorized";
      map.set(cat, (map.get(cat) || 0) + 1);
    }
    return Array.from(map.entries()).sort((a, b) => b[1] - a[1]);
  }, [mistakes]);

  const filteredMistakes = useMemo(() => {
    if (mistakeCatFilter === "all") return mistakes;
    return mistakes.filter((m) => m.category === mistakeCatFilter);
  }, [mistakes, mistakeCatFilter]);

  const loadNote = useCallback(async () => {
    const repo = selectedRepo || projects[0]?.repo_id || "sendrin";
    setNoteError("");
    try {
      if (noteType === "coaching") {
        const res = await apiGet<{ content: string }>(
          `/api/coaching?repo=${encodeURIComponent(repo)}&role=${encodeURIComponent(noteKey)}`
        );
        setNoteContent(res.content || "No coaching note recorded for this role.");
      } else if (noteType === "tech-review") {
        const res = await apiGet<{ content: string }>(
          `/api/tech-review?repo=${encodeURIComponent(repo)}&name=${encodeURIComponent(noteKey)}`
        );
        setNoteContent(res.content || "Empty tech review.");
      } else {
        const res = await apiGet<{ content: string }>(
          `/api/discussion?repo=${encodeURIComponent(repo)}&name=${encodeURIComponent(noteKey)}`
        );
        setNoteContent(res.content || "Empty discussion.");
      }
    } catch (e) {
      setNoteContent("");
      setNoteError(e instanceof Error ? e.message : "Not found");
    }
  }, [noteType, noteKey, selectedRepo, projects]);

  useEffect(() => {
    if (page === "quality") loadNote();
  }, [page, loadNote]);

  const waitingTasks = tasks.filter(
    (t) => t.status === "waiting-owner" || t.status === "review"
  );
  const inProgressTasks = tasks.filter((t) => t.status === "in-progress");
  const doneTasks = tasks.filter((t) => t.status === "done");
  const totalDonePages = Math.max(1, Math.ceil(doneTasks.length / donePageSize));
  const safeDonePage = Math.min(donePage, totalDonePages);
  const pagedDoneTasks = doneTasks.slice(
    (safeDonePage - 1) * donePageSize,
    safeDonePage * donePageSize
  );

  return (
    <div className="app-shell">
      <aside className={`sidebar ${sidebarOpen ? "open" : ""} ${sidebarCollapsed ? "collapsed" : ""}`}>
        <div className="brand-row">
          <div className="brand-left">
            <div className="brand-logo mono">AK</div>
            <div className="brand-text">
              <div className="brand-title">AgentKit</div>
              <div className="brand-sub">Control Plane</div>
            </div>
          </div>
          <button
            type="button"
            className="btn"
            style={{ height: 28, padding: "0 6px" }}
            title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={() => setSidebarCollapsed((v) => !v)}
          >
            {sidebarCollapsed ? <PanelLeftOpen size={14} /> : <PanelLeftClose size={14} />}
          </button>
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
          {NAV_ITEMS.filter(({ id }) => id !== "hq" || hqOverview?.enabled).map(({ id, label, Icon }) => {
            const count =
              id === "agents"
                ? scorecard.length
                : id === "tasks"
                  ? tasks.length + inbox.length
                  : id === "projects"
                    ? projects.length
                    : null;
            return (
              <button
                key={id}
                type="button"
                title={label}
                className={`nav-btn ${page === id ? "active" : ""}`}
                onClick={() => {
                  setPage(id);
                  setSidebarOpen(false);
                }}
              >
                <span className="nav-btn-left">
                  <Icon size={16} />
                  <span className="nav-label">{label}</span>
                </span>
                {count !== null && <span className="pill mono nav-count">{count}</span>}
              </button>
            );
          })}
        </nav>

        <div className="sidebar-utils">
          <button
            type="button"
            title="Ingest Tokens"
            className="nav-btn"
            onClick={() => {
              setTokensOpen(true);
              setSidebarOpen(false);
            }}
          >
            <span className="nav-btn-left">
              <KeyRound size={15} />
              <span className="nav-label">Ingest Tokens</span>
            </span>
          </button>

          <button
            type="button"
            title={theme === "light" ? "Dark Theme" : "Light Theme"}
            className="nav-btn"
            onClick={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
          >
            <span className="nav-btn-left">
              {theme === "light" ? <Moon size={15} /> : <Sun size={15} />}
              <span className="nav-label">{theme === "light" ? "Dark Theme" : "Light Theme"}</span>
            </span>
          </button>

          {me?.authenticated && (
            <div className="sidebar-user-row">
              <div className="sidebar-user-meta" style={{ minWidth: 0 }}>
                <div style={{ fontSize: 12, fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {me.user?.name || me.user?.email || "Owner"}
                </div>
                <div className="mono" style={{ fontSize: 10, color: "var(--text-dim)" }}>
                  {me.active_org?.role || "admin"}
                </div>
              </div>
              <button
                type="button"
                className="btn"
                style={{ height: 28, padding: "0 8px" }}
                title="Logout"
                onClick={async () => {
                  await apiPost("/auth/logout");
                  window.location.reload();
                }}
              >
                <LogOut size={13} />
              </button>
            </div>
          )}
        </div>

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
          </div>

          <div className="topbar-actions">
            <button
              type="button"
              className="btn"
              title="Items needing attention"
              onClick={() => setPage("overview")}
            >
              <Bell size={14} />
              <span className="mono">{(overview?.attention || []).length}</span>
            </button>

            <button
              type="button"
              className={`btn ${live ? "pill-green" : ""}`}
              onClick={() => setLive((v) => !v)}
            >
              ● {live ? "Live 15s" : "Paused"}
            </button>

            <button
              type="button"
              className="btn"
              onClick={() => {
                refreshAll();
                showToast("Refreshed workspace telemetry");
              }}
              title="Refresh"
            >
              <RefreshCw size={14} />
            </button>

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
          <div className="page-body">
            <div className="page-head">
              <div>
                <div className="breadcrumb mono">
                  <span>Control Plane</span> / <span>Overview</span>
                </div>
                <h1 className="page-head-title">Executive Overview</h1>
                <p className="page-head-sub">Live team health, pending decisions, and CEO inbox queue</p>
              </div>
            </div>
            {loading ? (
              <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div className="skeleton-line" style={{ width: "35%" }} />
                <div className="skeleton-line" style={{ width: "75%" }} />
                <div className="skeleton-line" style={{ width: "55%" }} />
              </div>
            ) : (
            <section className="kpi-grid">
              <button type="button" className="kpi-card" onClick={() => setPage("tasks")}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span className="kpi-label mono">TASKS DONE</span>
                  <span title="Completed tasks synced from GitHub and local queues">
                    <Info size={12} color="var(--text-dim)" />
                  </span>
                </div>
                <span className="kpi-value mono">{kpis?.done_tasks ?? doneTasks.length}</span>
                <div className="kpi-bar" style={{ background: "var(--accent)" }} />
                <span className="kpi-sub">
                  {kpis?.open_tasks ?? 0} open · {kpis?.waiting_owner_tasks ?? waitingTasks.length} needs decision
                </span>
              </button>

              <button type="button" className="kpi-card" onClick={() => setPage("quality")}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span className="kpi-label mono">FIRST-PASS</span>
                  <span title="Percentage of reviewed PRs approved on the first review round">
                    <Info size={12} color="var(--text-dim)" />
                  </span>
                </div>
                <span className="kpi-value mono">
                  {kpis?.first_pass_pct !== null && kpis?.first_pass_pct !== undefined
                    ? `${kpis.first_pass_pct}%`
                    : "—"}
                </span>
                <div className="kpi-bar" style={{ background: "var(--amber)" }} />
                <span className="kpi-sub">Approved on 1st review</span>
              </button>

              <button type="button" className="kpi-card" onClick={() => setPage("quality")}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span className="kpi-label mono">TRACKING QUALITY</span>
                  <span title="Share of post-fix events attributed to a concrete agent role">
                    <Info size={12} color="var(--text-dim)" />
                  </span>
                </div>
                <span className="kpi-value mono">
                  {(kpis?.attribution?.post_fix?.role_pct ?? kpis?.role_attributed_pct) !== null &&
                  (kpis?.attribution?.post_fix?.role_pct ?? kpis?.role_attributed_pct) !== undefined
                    ? `${kpis?.attribution?.post_fix?.role_pct ?? kpis?.role_attributed_pct}%`
                    : "—"}
                </span>
                <div className="kpi-bar" style={{ background: "var(--accent)" }} />
                <span className="kpi-sub">
                  Post-fix
                  {kpis?.attribution?.pre_fix?.role_pct !== undefined &&
                  kpis?.attribution?.pre_fix?.role_pct !== null
                    ? ` (${kpis.attribution.pre_fix.role_pct}% legacy)`
                    : ""}
                </span>
              </button>

              <button type="button" className="kpi-card" onClick={() => setPage("activity")}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span className="kpi-label mono">GUARDRAIL BLOCKS</span>
                  <span title="Enforcement blocks triggered by guard-check across sessions">
                    <Info size={12} color="var(--text-dim)" />
                  </span>
                </div>
                <span className="kpi-value mono">{kpis?.guardrail_blocks ?? 0}</span>
                <div className="kpi-bar" style={{ background: "var(--rose)" }} />
                <span className="kpi-sub">
                  {kpis?.enforcement_overrides ?? overview?.owner_activity?.total ?? 0} owner actions
                </span>
              </button>

              <button type="button" className="kpi-card" onClick={() => setPage("agents")}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span className="kpi-label mono">RUN COST (7D)</span>
                  <span title="Recorded model execution cost across agent runs">
                    <Info size={12} color="var(--text-dim)" />
                  </span>
                </div>
                <span className="kpi-value mono">
                  {kpis?.has_token_data && kpis?.cost_usd !== null && kpis?.cost_usd !== undefined
                    ? `$${kpis.cost_usd.toFixed(2)}`
                    : "no data"}
                </span>
                <div className="kpi-bar" style={{ background: "var(--secondary)" }} />
                <span className="kpi-sub">
                  {kpis?.total_events ? `${kpis.total_events} total events` : "Claude + Gemini"}
                </span>
              </button>
            </section>
            )}

            <div className="overview-flow-grid">
              <AgentFlowPipeline
                scorecard={scorecard}
                events={events}
                mistakes={mistakes}
                inboxCount={inbox.filter((i) => i.status === "queued").length}
                repoFilter={selectedRepo}
                statusFilter={statusFilter}
                onStatusFilterChange={setStatusFilter}
                statusCounts={statusCounts}
                onSelectAgent={setSelectedAgent}
              />
            </div>

            <AnalyticsBento
              scorecard={scorecard}
              mistakes={mistakes}
              events={events}
              overview={overview}
              onSelectAgent={setSelectedAgent}
            />

            <div className="split-2">
              <section className="panel">
                <div className="panel-header">
                  <h2 className="panel-title">Needs Your Decision &amp; Issues</h2>
                  <span className="pill pill-amber mono">
                    {(overview?.attention || []).length} items
                  </span>
                </div>
                <div className="list-stack">
                  {(overview?.attention || []).length === 0 ? (
                    <div className="list-row" style={{ color: "var(--text-dim)" }}>
                      Nothing waiting for your decision right now.
                    </div>
                  ) : (
                    (overview?.attention || []).map((item) => (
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
          </div>
        )}

        {/* AGENTS PAGE */}
        {page === "agents" && (
          <div className="page-body">
            <div className="page-head">
              <div>
                <h1 className="page-head-title">Agents &amp; Runtime</h1>
                <p className="page-head-sub">Unified org hierarchy, live model usage, inspector &amp; system exclusions</p>
              </div>
            </div>

            <AgentFlowPipeline
              scorecard={scorecard}
              events={events}
              mistakes={mistakes}
              inboxCount={inbox.filter((i) => i.status === "queued").length}
              repoFilter={selectedRepo}
              statusFilter={statusFilter}
              onStatusFilterChange={setStatusFilter}
              statusCounts={statusCounts}
              onSelectAgent={setSelectedAgent}
            />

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
                {(scorecardData?.system_scorecard || scorecardData?.system_agents || []).map((sa) => (
                  <span key={sa.agent} className="pill mono">
                    <Bot size={12} /> {sa.agent} · {sa.events} ev
                  </span>
                ))}
                <span className="pill pill-green mono">
                  Stale sessions: {scorecardData?.stale_sessions ?? 0}
                </span>
              </div>
            </section>
          </div>
        )}

        {/* TASKS & INBOX KANBAN PAGE */}
        {page === "tasks" && (
          <div className="page-body fixed">
            <div className="page-head">
              <div>
                <h1 className="page-head-title">Tasks &amp; CEO Inbox</h1>
                <p className="page-head-sub">Queued requirements, active work, and GitHub PRs awaiting your decision</p>
              </div>
            </div>
            <section className="kanban-grid">
            {(() => {
              const queuedInbox = inbox.filter((i) => i.status === "queued");
              const activeInbox = inbox.filter((i) => i.status === "claimed" || i.status === "in_progress");
              const decisionInbox = inbox.filter((i) => i.status === "needs_info" || i.status === "blocked");
              const closedInbox = inbox.filter((i) => i.status === "done" || i.status === "rejected" || i.status === "cancelled");
              const renderInboxCard = (i: InboxItem, badgeCls: string) => (
                <button
                  key={i.inbox_id}
                  type="button"
                  className="kanban-card"
                  style={{ textAlign: "left" }}
                  onClick={() => setSelectedInbox(i)}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", width: "100%" }}>
                    <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                      {i.repo_id} · {i.inbox_id}
                    </span>
                    <span className={`pill ${badgeCls} mono`}>{i.status}</span>
                  </div>
                  <div style={{ fontWeight: 600 }}>{i.title}</div>
                  <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                    {i.priority}{i.status_note ? ` · ${i.status_note.slice(0, 90)}${i.status_note.length > 90 ? "…" : ""}` : ""}
                  </div>
                </button>
              );
              return (
                <>
            <div className="kanban-col">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>CEO Inbox</strong>
                <span className="pill pill-green mono">{queuedInbox.length}</span>
              </div>
              <div className="kanban-col-scroll">
                {queuedInbox.map((i) => renderInboxCard(i, "pill-green"))}
              </div>
            </div>

            <div className="kanban-col">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>In Progress</strong>
                <span className="pill pill-sec mono">{activeInbox.length + inProgressTasks.length}</span>
              </div>
              <div className="kanban-col-scroll">
                {activeInbox.map((i) => renderInboxCard(i, "pill-green"))}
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
            </div>

            <div className="kanban-col">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>Needs Decision</strong>
                <span className="pill pill-amber mono">{decisionInbox.length + waitingTasks.length}</span>
              </div>
              <div className="kanban-col-scroll">
                {decisionInbox.map((i) => renderInboxCard(i, "pill-amber"))}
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
            </div>

            <div className="kanban-col">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>Done</strong>
                <span className="pill mono">{closedInbox.length + doneTasks.length}</span>
              </div>
              <div className="kanban-col-scroll">
                {safeDonePage === 1 && closedInbox.map((i) => renderInboxCard(i, i.status === "rejected" ? "pill-rose" : ""))}
                {pagedDoneTasks.map((t) => (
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
              {totalDonePages > 1 && (
                <div className="kanban-col-footer">
                  <button
                    type="button"
                    className="btn"
                    style={{ height: 26, padding: "0 8px", fontSize: 11 }}
                    disabled={safeDonePage <= 1}
                    onClick={() => setDonePage((p) => Math.max(1, p - 1))}
                  >
                    ← Prev
                  </button>
                  <span className="mono" style={{ color: "var(--text-dim)" }}>
                    {safeDonePage} / {totalDonePages}
                  </span>
                  <button
                    type="button"
                    className="btn"
                    style={{ height: 26, padding: "0 8px", fontSize: 11 }}
                    disabled={safeDonePage >= totalDonePages}
                    onClick={() => setDonePage((p) => Math.min(totalDonePages, p + 1))}
                  >
                    Next →
                  </button>
                </div>
              )}
            </div>
                </>
              );
            })()}
          </section>
          </div>
        )}

        {/* QUALITY & AUDITS PAGE */}
        {page === "quality" && (
          <div className="page-body">
            <div className="page-head">
              <div>
                <h1 className="page-head-title">Quality, Mistakes &amp; CTO Insights</h1>
                <p className="page-head-sub">
                  Individual mistake ledger, guardrail blocks, CTO coaching notes, tech reviews &amp; discussions
                </p>
              </div>
            </div>

            <div className="split-2">
              <section className="panel">
                <div className="panel-header">
                  <h2 className="panel-title">Mistakes by Category ({mistakes.length})</h2>
                  {mistakeCatFilter !== "all" && (
                    <button type="button" className="btn" onClick={() => setMistakeCatFilter("all")}>
                      Show All
                    </button>
                  )}
                </div>
                <div className="list-stack">
                  {mistakeCategories.length === 0 ? (
                    <div className="list-row" style={{ color: "var(--text-dim)" }}>
                      No mistakes recorded yet.
                    </div>
                  ) : (
                    mistakeCategories.map(([cat, count]) => (
                      <button
                        key={cat}
                        type="button"
                        className="list-row"
                        style={{
                          cursor: "pointer",
                          width: "100%",
                          textAlign: "left",
                          borderColor: mistakeCatFilter === cat ? "var(--rose)" : undefined,
                        }}
                        onClick={() => setMistakeCatFilter((c) => (c === cat ? "all" : cat))}
                      >
                        <span className="mono">{cat}</span>
                        <span className="pill pill-rose mono">{count}</span>
                      </button>
                    ))
                  )}
                </div>
              </section>

              <section className="panel">
                <div className="panel-header">
                  <h2 className="panel-title">CTO Coaching, Tech Reviews &amp; Discussions</h2>
                </div>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
                  <select
                    className="select-ctrl"
                    value={noteType}
                    onChange={(e) => {
                      const v = e.target.value as "coaching" | "tech-review" | "discussion";
                      setNoteType(v);
                      setNoteKey(v === "coaching" ? "builder" : v === "tech-review" ? "2026-12-11" : "latest");
                    }}
                  >
                    <option value="coaching">Coaching Note</option>
                    <option value="tech-review">CTO Tech Review</option>
                    <option value="discussion">Agent Discussion</option>
                  </select>
                  <input
                    className="input-ctrl"
                    style={{ flex: 1, minWidth: 160, height: 34, padding: "0 10px" }}
                    placeholder={noteType === "coaching" ? "role (e.g. builder)" : "file name (e.g. 2026-12-11)"}
                    value={noteKey}
                    onChange={(e) => setNoteKey(e.target.value)}
                  />
                  <button type="button" className="btn btn-primary" onClick={loadNote}>
                    Load
                  </button>
                </div>
                {noteError ? (
                  <div className="list-row" style={{ color: "var(--text-dim)" }}>
                    {noteError} (local markdown notes are available when running in local workspace mode).
                  </div>
                ) : (
                  <pre
                    style={{
                      background: "var(--bg)",
                      border: "1px solid var(--border)",
                      borderRadius: 8,
                      padding: 12,
                      fontSize: 12,
                      whiteSpace: "pre-wrap",
                      maxHeight: 220,
                      overflowY: "auto",
                      margin: 0,
                    }}
                  >
                    {noteContent}
                  </pre>
                )}
              </section>
            </div>

            <section className="panel">
              <div className="panel-header">
                <div>
                  <h2 className="panel-title">Individual Mistake Details ({filteredMistakes.length})</h2>
                  <p className="panel-sub">Root cause, caught_by, check added, and affected files</p>
                </div>
              </div>
              <div className="list-stack">
                {filteredMistakes.length === 0 ? (
                  <div className="list-row" style={{ color: "var(--text-dim)" }}>
                    No mistakes match the selected category.
                  </div>
                ) : (
                  filteredMistakes.map((m, idx) => (
                    <div
                      key={m.mistake_id || m.id || idx}
                      className="list-row"
                      style={{ flexDirection: "column", alignItems: "flex-start", gap: 6 }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", width: "100%", flexWrap: "wrap", gap: 8 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          <RoleAvatar role={m.agent} size="sm" />
                          <strong>{formatRoleName(m.agent)}</strong>
                          {m.model && <ModelBadge model={m.model} />}
                          <span className="pill pill-rose mono">{m.category}</span>
                          {m.severity && <span className="pill pill-amber mono">{m.severity}</span>}
                        </div>
                        <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                          {m.caught_by && <span className="pill mono">caught: {m.caught_by}</span>}
                          {m.task_id && <span className="pill mono">{m.task_id}</span>}
                          <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                            {m.ts?.slice(0, 16).replace("T", " ") || ""}
                          </span>
                        </div>
                      </div>
                      <div style={{ fontSize: 13 }}>{m.description || m.summary || "—"}</div>
                      {m.check_added && (
                        <div style={{ fontSize: 12, color: "var(--accent)" }}>
                          <strong>Check added:</strong> {m.check_added}
                        </div>
                      )}
                      {m.files && m.files.length > 0 && (
                        <div className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                          Files: {m.files.join(", ")}
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
            </section>
          </div>
        )}

        {/* ACTIVITY LOG PAGE */}
        {page === "activity" && (
          <div className="page-body fixed">
            <section className="panel activity-panel">
            <div className="panel-header">
              <div>
                <h2 className="panel-title">Activity &amp; Owner Audit Log</h2>
                <p className="panel-sub">
                  Showing {pagedEvents.length} of {filteredEvents.length} matching events
                </p>
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <input
                  className="input-ctrl"
                  style={{ width: 200, height: 34, padding: "0 10px" }}
                  placeholder="Filter task, repo, summary..."
                  value={eventQuery}
                  onChange={(e) => setEventQuery(e.target.value)}
                />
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
                <select
                  className="select-ctrl"
                  value={eventTypeFilter}
                  onChange={(e) => setEventTypeFilter(e.target.value)}
                >
                  <option value="all">All Types</option>
                  {Array.from(new Set(events.map((e) => e.event_type))).map((et) => (
                    <option key={et} value={et}>
                      {et}
                    </option>
                  ))}
                </select>
                <select
                  className="select-ctrl"
                  value={eventModelFilter}
                  onChange={(e) => setEventModelFilter(e.target.value)}
                >
                  <option value="all">All Models</option>
                  {Array.from(new Set(events.map((e) => e.model || "unrecorded"))).map((md) => (
                    <option key={md} value={md}>
                      {md}
                    </option>
                  ))}
                </select>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12 }}>
                  <input
                    type="checkbox"
                    checked={includeHooks}
                    onChange={(e) => setIncludeHooks(e.target.checked)}
                  />
                  Hooks
                </label>
                {(eventQuery || eventAgentFilter !== "all" || eventTypeFilter !== "all" || eventModelFilter !== "all") && (
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      setEventQuery("");
                      setEventAgentFilter("all");
                      setEventTypeFilter("all");
                      setEventModelFilter("all");
                    }}
                  >
                    Clear
                  </button>
                )}
              </div>
            </div>

            <div className="activity-scroll">
              <div className="list-stack">
                {pagedEvents.length === 0 ? (
                  <div className="list-row" style={{ color: "var(--text-dim)" }}>
                    0 events match the current filter.
                  </div>
                ) : (
                  pagedEvents.map((ev) => (
                    <div key={ev.event_id} className="list-row">
                      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                        <RoleAvatar role={ev.agent} size="sm" />
                        <div>
                          <div className="list-row-title">{ev.summary || ev.event_type}</div>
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
                  ))
                )}
              </div>
            </div>

            <div className="pagination-bar">
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                  Rows per page:
                </span>
                <select
                  className="select-ctrl"
                  style={{ height: 30 }}
                  value={eventPageSize}
                  onChange={(e) => setEventPageSize(Number(e.target.value))}
                >
                  <option value={25}>25</option>
                  <option value={50}>50</option>
                  <option value={100}>100</option>
                </select>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <button
                  type="button"
                  className="btn"
                  style={{ height: 30 }}
                  disabled={safeEventPage <= 1}
                  onClick={() => setEventPage((p) => Math.max(1, p - 1))}
                >
                  ← Prev
                </button>
                <span className="mono" style={{ fontSize: 12 }}>
                  Page {safeEventPage} of {totalEventPages}
                </span>
                <button
                  type="button"
                  className="btn"
                  style={{ height: 30 }}
                  disabled={safeEventPage >= totalEventPages}
                  onClick={() => setEventPage((p) => Math.min(totalEventPages, p + 1))}
                >
                  Next →
                </button>
              </div>
            </div>
          </section>
          </div>
        )}

        {page === "hq" && hqOverview?.enabled && (
          <div className="page-body">
            <div className="page-head"><div>
              <h1 className="page-head-title">HQ & Schedules</h1>
              <p className="page-head-sub">Company expert profiles and read-only scheduler monitoring. Engineering agents remain in the Agents view.</p>
            </div></div>
            <section className="panel">
              <h2 className="panel-title">Company specialists</h2>
              <p className="page-head-sub">Configured profiles are not independently running processes. Only received, authorized telemetry counts as observed activity.</p>
              <div className="agent-grid">{hqOverview.specialists.map((s) => (
                <div className="agent-card" key={s.id}>
                  <div className="agent-card-top"><strong>{s.label}</strong><span className="pill mono">{s.configured ? "Configured" : "Not configured"}</span></div>
                  <div className="agent-meta-row"><span className={`pill mono ${s.activity === "observed" ? "pill-green" : "pill-amber"}`}>
                    {s.activity === "observed" ? "Observed" : s.activity === "stale" ? "Stale" : "Activity unknown"}</span></div>
                  <div className="list-row-sub">Last observed: {s.last_observed || "—"}</div>
                  <div className="list-row-sub">Reported task: {s.task_id || "—"}</div>
                </div>
              ))}</div>
            </section>
            <section className="panel">
              <h2 className="panel-title">Schedules &amp; automations</h2>
              <p className="page-head-sub">{hqOverview.schedules.source || "Source unavailable"}</p>
              <div className="list-stack">{hqOverview.schedules.items.length === 0 ? <div className="list-row">{
                hqOverview.schedules.source_status === "observed" ? "No schedules returned by source" : "Schedule status unknown — no verified data"} </div> :
                hqOverview.schedules.items.map((schedule, index) => (
                  <div className="list-row" key={schedule.id || index}>
                    <div><strong>{schedule.name || schedule.id || "Unnamed schedule"}</strong>
                      <div className="list-row-sub">{schedule.source || "Unknown source"} · {schedule.state || "Unknown state"}</div>
                      <div className="list-row-sub">Next: {schedule.next_run || "unknown"} · Last: {schedule.last_run || "unknown"}</div></div>
                    <span className="pill mono">{schedule.last_result || "Unknown result"}</span>
                  </div>
                ))}
              </div>
            </section>
          </div>
        )}

        {/* PROJECTS PAGE */}
        {page === "projects" && (
          <div className="page-body">
            <div className="page-head">
              <div>
                <h1 className="page-head-title">Connected Projects ({projects.length})</h1>
                <p className="page-head-sub">GitHub sync status, setup profile &amp; workspace onboarding</p>
              </div>
              <button type="button" className="btn btn-primary" onClick={() => setWsOpen(true)}>
                <FolderGit2 size={14} /> Manage GitHub Sync
              </button>
            </div>
            <section className="panel">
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
          </div>
        )}
      </main>

      <AgentDrawer agent={selectedAgent} repoFilter={selectedRepo} onClose={() => setSelectedAgent(null)} />
      <TaskDrawer task={selectedTask} onClose={() => setSelectedTask(null)} />
      <InboxDrawer
        item={selectedInbox}
        onClose={() => setSelectedInbox(null)}
        onUpdated={(msg) => {
          refreshAll();
          showToast(msg);
        }}
      />
      <CeoRequestModal
        open={ceoModalOpen}
        projects={projects}
        onClose={() => setCeoModalOpen(false)}
        onCreated={(msg) => {
          refreshAll();
          showToast(msg || "Requirement saved");
        }}
      />
      <WorkspaceDrawer
        open={wsOpen}
        ghStatus={ghStatus}
        onClose={() => setWsOpen(false)}
        onSynced={() => {
          refreshAll();
          showToast("GitHub repository synced");
        }}
      />
      <TokensModal open={tokensOpen} projects={projects} onClose={() => setTokensOpen(false)} />

      {toastMsg && (
        <div className="toast-banner" role="status">
          <span style={{ color: "var(--accent)" }}>✓ {toastMsg}</span>
          <button
            type="button"
            className="btn"
            style={{ height: 24, padding: "0 6px" }}
            onClick={() => setToastMsg("")}
          >
            <X size={12} />
          </button>
        </div>
      )}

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
