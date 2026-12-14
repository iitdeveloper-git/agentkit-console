import React, { useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Cpu,
  GitBranch,
  Layers,
  Maximize2,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { apiGet } from "../api";
import { EventItem, MistakeItem, OverviewData, ScorecardAgent } from "../types";
import { formatRoleName, ModelBadge, RoleAvatar } from "./Avatars";

const ROLE_ACCENT: Record<string, { color: string; bg: string; glow: string; sub: string }> = {
  owner: { color: "var(--amber)", bg: "var(--am-bg)", glow: "rgba(217, 119, 6, 0.24)", sub: "Final say" },
  cto: { color: "var(--amber)", bg: "var(--am-bg)", glow: "rgba(217, 119, 6, 0.22)", sub: "Plan & review" },
  "product-manager": { color: "var(--secondary)", bg: "var(--sec-bg)", glow: "rgba(180, 83, 9, 0.2)", sub: "Specs & RICE" },
  manager: { color: "var(--secondary)", bg: "var(--sec-bg)", glow: "rgba(180, 83, 9, 0.2)", sub: "Queue & gates" },
  "market-analyst": { color: "var(--info)", bg: "var(--in-bg)", glow: "rgba(37, 99, 235, 0.22)", sub: "Market intel" },
  "sales-marketing": { color: "var(--amber)", bg: "var(--am-bg)", glow: "rgba(217, 119, 6, 0.2)", sub: "GTM & growth" },
  architect: { color: "var(--secondary)", bg: "var(--sec-bg)", glow: "rgba(180, 83, 9, 0.2)", sub: "System design" },
  builder: { color: "var(--accent)", bg: "var(--accent-bg)", glow: "rgba(21, 128, 61, 0.3)", sub: "Implement code" },
  reviewer: { color: "var(--info)", bg: "var(--in-bg)", glow: "rgba(37, 99, 235, 0.24)", sub: "Review PRs" },
  tester: { color: "var(--accent)", bg: "var(--accent-bg)", glow: "rgba(21, 128, 61, 0.24)", sub: "Run tests" },
  security: { color: "var(--rose)", bg: "var(--ro-bg)", glow: "rgba(220, 38, 38, 0.22)", sub: "Audit & rules" },
  deployer: { color: "var(--info)", bg: "var(--in-bg)", glow: "rgba(37, 99, 235, 0.22)", sub: "Ship & health" },
  orchestrator: { color: "var(--info)", bg: "var(--in-bg)", glow: "rgba(37, 99, 235, 0.2)", sub: "Dispatch runs" },
  verifier: { color: "var(--accent)", bg: "var(--accent-bg)", glow: "rgba(21, 128, 61, 0.24)", sub: "Verify checks" },
  "ui-ux": { color: "var(--amber)", bg: "var(--am-bg)", glow: "rgba(217, 119, 6, 0.2)", sub: "Design & UX" },
  docs: { color: "var(--text-dim)", bg: "var(--surface-2)", glow: "rgba(115, 115, 115, 0.16)", sub: "Docs & guides" },
};

interface FlowNodeSpec {
  role: string;
  label: string;
  xPct: number;
  yPct: number;
}

const FLOW_NODES: FlowNodeSpec[] = [
  { role: "owner", label: "CEO (You)", xPct: 50, yPct: 9 },
  { role: "cto", label: "CTO", xPct: 30.5, yPct: 28 },
  { role: "product-manager", label: "Product Mgr", xPct: 73, yPct: 28 },
  { role: "manager", label: "Eng Manager", xPct: 30.5, yPct: 48 },
  { role: "market-analyst", label: "Market Analyst", xPct: 63, yPct: 48 },
  { role: "sales-marketing", label: "Sales & Mktg", xPct: 85, yPct: 48 },
  { role: "architect", label: "Architect", xPct: 11, yPct: 70 },
  { role: "builder", label: "Builder", xPct: 30.5, yPct: 70 },
  { role: "reviewer", label: "Reviewer", xPct: 50, yPct: 70 },
  { role: "tester", label: "Tester", xPct: 69.5, yPct: 70 },
  { role: "security", label: "Security", xPct: 89, yPct: 70 },
  { role: "deployer", label: "Deployer", xPct: 11, yPct: 90 },
  { role: "orchestrator", label: "Orchestrator", xPct: 30.5, yPct: 90 },
  { role: "verifier", label: "Verifier", xPct: 50, yPct: 90 },
  { role: "ui-ux", label: "UI/UX", xPct: 69.5, yPct: 90 },
  { role: "docs", label: "Docs", xPct: 89, yPct: 90 },
];

const ROLE_ALIASES: Record<string, string> = {
  "ui-ux-designer": "ui-ux",
  "eng-manager": "manager",
};

export const AgentFlowPipeline: React.FC<{
  scorecard: ScorecardAgent[];
  events: EventItem[];
  mistakes: MistakeItem[];
  inboxCount: number;
  repoFilter?: string;
  statusFilter: string;
  onStatusFilterChange: (f: string) => void;
  statusCounts: { working: number; waiting: number; blocked: number; idle: number };
  onSelectAgent: (ag: ScorecardAgent) => void;
}> = ({
  scorecard,
  events,
  mistakes,
  inboxCount,
  repoFilter,
  statusFilter,
  onStatusFilterChange,
  statusCounts,
  onSelectAgent,
}) => {
  const [zoom, setZoom] = useState(1);
  const [inspectorTab, setInspectorTab] = useState<"details" | "logs" | "metrics" | "coaching">("details");
  const [inspectedRole, setInspectedRole] = useState<string>("");
  const [coachingText, setCoachingText] = useState<string>("");
  const [coachingLoading, setCoachingLoading] = useState(false);

  const byRole = useMemo(() => {
    const m = new Map<string, ScorecardAgent>();
    for (const a of scorecard) {
      const k = a.agent.toLowerCase();
      m.set(k, a);
      const alias = ROLE_ALIASES[k];
      if (alias && !m.has(alias)) m.set(alias, a);
    }
    return m;
  }, [scorecard]);

  const activeRole = useMemo(() => {
    if (inspectedRole) return inspectedRole;
    const working = scorecard.find((s) => s.status === "working");
    if (working) return ROLE_ALIASES[working.agent.toLowerCase()] || working.agent.toLowerCase();
    if (byRole.has("builder")) return "builder";
    return scorecard[0]?.agent.toLowerCase() || "builder";
  }, [inspectedRole, byRole, scorecard]);

  const inspectedAgent: ScorecardAgent = useMemo(() => {
    const found = byRole.get(activeRole);
    if (found) return found;
    if (activeRole === "owner") {
      return {
        agent: "owner",
        status: inboxCount > 0 ? "waiting" : "idle",
        events: inboxCount,
        mistakes: 0,
        first_pass_pct: null,
        models: [],
        tasks_done: 0,
        pending_count: inboxCount,
        current_task: `${inboxCount} queued in CEO Inbox`,
      };
    }
    return {
      agent: activeRole,
      status: "idle",
      events: 0,
      mistakes: 0,
      first_pass_pct: null,
      models: [],
      tasks_done: 0,
      pending_count: 0,
    };
  }, [byRole, activeRole, inboxCount]);

  const roleEvents = useMemo(() => {
    return events
      .filter((e) => {
        const k = (e.agent || "").toLowerCase();
        return k === activeRole || ROLE_ALIASES[k] === activeRole;
      })
      .slice(0, 12);
  }, [events, activeRole]);

  const roleMistakes = useMemo(() => {
    return mistakes.filter((m) => {
      const k = (m.agent || "").toLowerCase();
      return k === activeRole || ROLE_ALIASES[k] === activeRole;
    });
  }, [mistakes, activeRole]);

  useEffect(() => {
    if (inspectorTab !== "coaching") return;
    setCoachingLoading(true);
    const repo = repoFilter || "sendrin";
    apiGet<{ content?: string }>(`/api/coaching?repo=${encodeURIComponent(repo)}&role=${encodeURIComponent(activeRole)}`)
      .then((d) => setCoachingText(d.content || "No coaching note recorded for this role."))
      .catch(() => setCoachingText("No coaching note recorded for this role."))
      .finally(() => setCoachingLoading(false));
  }, [inspectorTab, activeRole, repoFilter]);

  const builderAg = byRole.get("builder");
  const builderDone = builderAg ? (builderAg.tasks_done ?? builderAg.completed_week ?? builderAg.done_count ?? 0) : 0;

  return (
    <div className="exec-split-layout">
      {/* LEFT: Interactive Execution Flow */}
      <section className="panel pipeline-panel">
        <div className="panel-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <GitBranch size={16} color="var(--accent)" />
            <div>
              <h2 className="panel-title">Execution Flow</h2>
              <p className="panel-sub">
                Live AgentKit hierarchy · Click any pill node to inspect in real time
              </p>
            </div>
          </div>

          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            <div className="zoom-controls">
              <button
                type="button"
                className="icon-btn"
                title="Zoom Out"
                onClick={() => setZoom((z) => Math.max(0.82, +(z - 0.08).toFixed(2)))}
              >
                <ZoomOut size={13} />
              </button>
              <button
                type="button"
                className="icon-btn"
                title="Zoom In"
                onClick={() => setZoom((z) => Math.min(1.16, +(z + 0.08).toFixed(2)))}
              >
                <ZoomIn size={13} />
              </button>
              <button
                type="button"
                className="btn-ghost"
                style={{ fontSize: 11, padding: "4px 8px" }}
                onClick={() => setZoom(1)}
              >
                <Maximize2 size={11} /> Fit View
              </button>
            </div>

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
                onClick={() => onStatusFilterChange(key)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="flow-canvas-scroll">
          <div
            className="flow-canvas"
            style={{ transform: `scale(${zoom})`, transformOrigin: "top center" }}
          >
            {/* Curved Bezier SVG Connectors */}
            <svg
              className="flow-svg"
              viewBox="0 0 1000 500"
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              {/* CEO -> CTO & PM */}
              <path d="M 500 56 C 500 102, 305 94, 305 132" className="flow-edge lit" />
              <path d="M 500 56 C 500 102, 730 94, 730 132" className="flow-edge lit" />

              {/* CTO -> Eng Manager */}
              <path d="M 305 156 L 305 232" className="flow-edge lit" />

              {/* PM -> Market Analyst & Sales & Mktg */}
              <path d="M 730 156 C 730 198, 630 194, 630 232" className="flow-edge" />
              <path d="M 730 156 C 730 198, 850 194, 850 232" className="flow-edge" />

              {/* Eng Manager -> Execution Bus -> Row 4A */}
              <path d="M 305 256 C 305 302, 110 296, 110 342" className="flow-edge" />
              <path d="M 305 256 L 305 342" className="flow-edge lit" />
              <path d="M 305 256 C 305 302, 500 296, 500 342" className="flow-edge lit" />
              <path d="M 305 256 C 305 302, 695 296, 695 342" className="flow-edge" />
              <path d="M 305 256 C 305 302, 890 296, 890 342" className="flow-edge" />

              {/* Row 4A -> Row 4B */}
              <path d="M 110 366 L 110 442" className="flow-edge" />
              <path d="M 305 366 L 305 442" className="flow-edge" />
              <path d="M 500 366 L 500 442" className="flow-edge" />
              <path d="M 695 366 L 695 442" className="flow-edge" />
              <path d="M 890 366 L 890 442" className="flow-edge" />
            </svg>

            {/* Edge Data Badges */}
            {inboxCount > 0 && (
              <span className="flow-edge-badge mono" style={{ left: "39%", top: "17%" }}>
                {inboxCount} queued
              </span>
            )}
            {builderDone > 0 && (
              <span className="flow-edge-badge mono" style={{ left: "30.5%", top: "59%" }}>
                {builderDone} done
              </span>
            )}

            {/* Pill Nodes */}
            {FLOW_NODES.map((node) => {
              const ag = byRole.get(node.role);
              const st =
                node.role === "owner"
                  ? inboxCount > 0
                    ? "waiting"
                    : "idle"
                  : ag?.status || "idle";
              const accent = ROLE_ACCENT[node.role] || ROLE_ACCENT.builder;
              const isSelected = activeRole === node.role;
              const done = ag ? (ag.tasks_done ?? ag.completed_week ?? ag.done_count ?? 0) : 0;
              const err = ag?.mistakes ?? 0;
              const dimmed =
                statusFilter !== "all" &&
                (node.role === "owner" ? st !== statusFilter : !ag || st !== statusFilter);

              const rawTask = (ag?.current_task || "").trim();
              const taskPrefix = rawTask && rawTask !== "—" && rawTask !== "-" ? `${rawTask} · ` : "";
              const sub =
                node.role === "owner"
                  ? `${inboxCount} inbox · final say`
                  : ag
                    ? `${taskPrefix}${ag.events} ev · ${done} done${err > 0 ? ` · ${err} err` : ""}`
                    : accent.sub;

              const passLabel =
                ag?.first_pass_pct !== null && ag?.first_pass_pct !== undefined
                  ? `${ag.first_pass_pct}% pass`
                  : "";
              const modelList = (ag?.models || []).slice(0, 2);

              return (
                <button
                  key={node.role}
                  type="button"
                  onClick={() => setInspectedRole(node.role)}
                  className={`flow-pill-node ${st}${isSelected ? " selected" : ""}${dimmed ? " dimmed" : ""}${ag && ag.events > 0 ? " active-role" : ""}`}
                  style={
                    {
                      left: `${node.xPct}%`,
                      top: `${node.yPct}%`,
                      "--node-color": accent.color,
                      "--node-bg": accent.bg,
                      "--node-glow": accent.glow,
                    } as React.CSSProperties
                  }
                  title={`Click to inspect ${node.label}`}
                >
                  <RoleAvatar role={node.role} size="sm" status={st} />
                  <div className="flow-pill-text">
                    <span className="flow-pill-title">{node.label}</span>
                    <span className="flow-pill-sub mono">{sub}</span>
                    {(modelList.length > 0 || passLabel) && (
                      <span className="flow-pill-models mono">
                        {modelList.map((m) => `${m.model} (${m.events})`).join(" · ")}
                        {modelList.length > 0 && passLabel ? " · " : ""}
                        {passLabel}
                      </span>
                    )}
                  </div>
                  <span className={`flow-status-dot ${st}`} />
                </button>
              );
            })}
          </div>
        </div>
      </section>

      {/* RIGHT: Live Agent Inspector */}
      <aside className="panel inspector-panel">
        <div className="inspector-tabs">
          {(
            [
              ["details", "Agent Details"],
              ["logs", "Execution Logs"],
              ["metrics", "Metrics"],
              ["coaching", "Coaching"],
            ] as const
          ).map(([tab, label]) => (
            <button
              key={tab}
              type="button"
              className={`inspector-tab${inspectorTab === tab ? " active" : ""}`}
              onClick={() => setInspectorTab(tab)}
            >
              {label}
            </button>
          ))}
        </div>

        {!inspectedAgent ? (
          <div className="list-row" style={{ color: "var(--text-dim)" }}>
            Select an agent node to inspect live details.
          </div>
        ) : (
          <div className="inspector-body">
            <div className="inspector-head">
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <RoleAvatar
                  role={inspectedAgent.agent}
                  size="md"
                  status={inspectedAgent.status}
                />
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <h3 className="panel-title" style={{ margin: 0 }}>
                      {formatRoleName(inspectedAgent.agent)}
                    </h3>
                    <span
                      className={`pill mono ${
                        inspectedAgent.status === "working"
                          ? "pill-green"
                          : inspectedAgent.status === "waiting"
                            ? "pill-amber"
                            : inspectedAgent.status === "blocked"
                              ? "pill-rose"
                              : ""
                      }`}
                    >
                      {inspectedAgent.status}
                    </span>
                  </div>
                  <span className="panel-sub">
                    {(ROLE_ACCENT[inspectedAgent.agent.toLowerCase()] || ROLE_ACCENT.builder).sub}
                  </span>
                </div>
              </div>
              <button
                type="button"
                className="btn-ghost"
                style={{ fontSize: 11, padding: "4px 8px" }}
                onClick={() => onSelectAgent(inspectedAgent)}
              >
                Full Drawer <ArrowRight size={12} />
              </button>
            </div>

            {inspectorTab === "details" && (
              <>
                <div className="inspector-task-box">
                  <div className="mono" style={{ fontSize: 10.5, color: "var(--text-dim)", marginBottom: 4 }}>
                    CURRENT / LATEST ACTIVITY
                  </div>
                  <div style={{ fontSize: 12.5, fontWeight: 500 }}>
                    {inspectedAgent.current_task ||
                      roleEvents[0]?.summary ||
                      "Standing by for next task dispatch."}
                  </div>
                  <div className="inspector-progress-track">
                    <div
                      className="inspector-progress-fill"
                      style={{
                        width: `${
                          inspectedAgent.first_pass_pct !== null &&
                          inspectedAgent.first_pass_pct !== undefined
                            ? inspectedAgent.first_pass_pct
                            : inspectedAgent.events > 0
                              ? 100
                              : 0
                        }%`,
                      }}
                    />
                  </div>
                </div>

                <div className="inspector-kv-list">
                  <div className="inspector-kv">
                    <span className="inspector-kv-k">
                      <Cpu size={13} /> Models
                    </span>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 4, justifyContent: "flex-end" }}>
                      {inspectedAgent.models?.length ? (
                        inspectedAgent.models.map((m) => (
                          <ModelBadge key={m.model} model={m.model} />
                        ))
                      ) : (
                        <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                          unrecorded
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="inspector-kv">
                    <span className="inspector-kv-k">
                      <Layers size={13} /> Tasks
                    </span>
                    <span className="mono" style={{ fontSize: 12 }}>
                      Done {inspectedAgent.tasks_done ?? inspectedAgent.completed_week ?? inspectedAgent.done_count ?? 0} · Pend {inspectedAgent.pending_count ?? 0}
                    </span>
                  </div>
                  <div className="inspector-kv">
                    <span className="inspector-kv-k">
                      <AlertTriangle size={13} /> Mistakes
                    </span>
                    <span
                      className="mono"
                      style={{
                        fontSize: 12,
                        color: inspectedAgent.mistakes > 0 ? "var(--rose)" : "var(--text-dim)",
                        fontWeight: inspectedAgent.mistakes > 0 ? 700 : 400,
                      }}
                    >
                      {inspectedAgent.mistakes}
                    </span>
                  </div>
                </div>

                <div>
                  <div
                    className="mono"
                    style={{
                      fontSize: 11,
                      color: "var(--text-dim)",
                      marginBottom: 6,
                      display: "flex",
                      justifyContent: "space-between",
                    }}
                  >
                    <span>MISTAKES &amp; ERRORS ({roleMistakes.length})</span>
                  </div>
                  <div className="inspector-history" style={{ marginBottom: 10 }}>
                    {roleMistakes.length === 0 ? (
                      <div className="list-row" style={{ fontSize: 12, color: "var(--text-dim)" }}>
                        No mistakes recorded for this role.
                      </div>
                    ) : (
                      roleMistakes.slice(0, 4).map((m, idx) => (
                        <div
                          key={m.id || m.mistake_id || idx}
                          className="inspector-log-item"
                          style={{ borderColor: "var(--ro-brd)", background: "var(--ro-bg)" }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5 }}>
                            <span className="pill pill-rose mono">{m.category}</span>
                            <span className="mono" style={{ color: "var(--text-dim)" }}>
                              {m.severity || "medium"}
                            </span>
                          </div>
                          <div style={{ fontSize: 12, marginTop: 4 }}>
                            {m.description || m.summary || "—"}
                          </div>
                          {(m.caught_by || m.check_added) && (
                            <div className="mono" style={{ fontSize: 10, color: "var(--text-dim)", marginTop: 3 }}>
                              {m.caught_by ? `caught by ${m.caught_by}` : ""}
                              {m.caught_by && m.check_added ? " · " : ""}
                              {m.check_added ? `check: ${m.check_added}` : ""}
                            </div>
                          )}
                        </div>
                      ))
                    )}
                  </div>
                </div>

                <div>
                  <div
                    className="mono"
                    style={{
                      fontSize: 11,
                      color: "var(--text-dim)",
                      marginBottom: 6,
                      display: "flex",
                      justifyContent: "space-between",
                    }}
                  >
                    <span>EXECUTION HISTORY</span>
                    <span>{roleEvents.length} recent</span>
                  </div>
                  <div className="inspector-history">
                    {roleEvents.length === 0 ? (
                      <div className="list-row" style={{ fontSize: 12, color: "var(--text-dim)" }}>
                        No events recorded for this role yet.
                      </div>
                    ) : (
                      roleEvents.slice(0, 4).map((ev) => (
                        <div key={ev.event_id} className="inspector-history-row">
                          <span className="flow-status-dot working" />
                          <span className="inspector-history-text">
                            {ev.summary || ev.event_type}
                          </span>
                          <span className="mono" style={{ fontSize: 10, color: "var(--text-dim)" }}>
                            {(ev.ts || "").slice(11, 16) || "—"}
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </>
            )}

            {inspectorTab === "logs" && (
              <div className="inspector-history" style={{ maxHeight: 340, overflowY: "auto" }}>
                {roleEvents.length === 0 ? (
                  <div className="list-row" style={{ fontSize: 12, color: "var(--text-dim)" }}>
                    No execution logs recorded for this agent.
                  </div>
                ) : (
                  roleEvents.map((ev) => (
                    <div key={ev.event_id} className="inspector-log-item">
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5, gap: 6 }}>
                        <span style={{ display: "inline-flex", gap: 4, flexWrap: "wrap", alignItems: "center" }}>
                          <span className="pill mono">{ev.event_type}</span>
                          {ev.model && <ModelBadge model={ev.model} />}
                          {ev.repo && (
                            <span className="mono" style={{ color: "var(--text-dim)" }}>{ev.repo}</span>
                          )}
                        </span>
                        <span className="mono" style={{ color: "var(--text-dim)" }}>
                          {(ev.ts || "").replace("T", " ").slice(0, 19)}
                        </span>
                      </div>
                      <div style={{ fontSize: 12, marginTop: 4 }}>
                        {ev.summary || ev.task_id || "—"}
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}

            {inspectorTab === "metrics" && (
              <div className="inspector-kv-list">
                <div className="inspector-kv">
                  <span className="inspector-kv-k">
                    <Activity size={13} /> Total Events
                  </span>
                  <span className="mono">{inspectedAgent.events}</span>
                </div>
                <div className="inspector-kv">
                  <span className="inspector-kv-k">First-Pass Approval</span>
                  <span className="mono">
                    {inspectedAgent.first_pass_pct !== null &&
                    inspectedAgent.first_pass_pct !== undefined
                      ? `${inspectedAgent.first_pass_pct}%`
                      : "—"}
                  </span>
                </div>
                <div className="inspector-kv">
                  <span className="inspector-kv-k">Completed / Pending</span>
                  <span className="mono">
                    {inspectedAgent.tasks_done ?? inspectedAgent.completed_week ?? inspectedAgent.done_count ?? 0} / {inspectedAgent.pending_count ?? 0}
                  </span>
                </div>
                <div className="inspector-kv">
                  <span className="inspector-kv-k">Mistakes / Error Rate</span>
                  <span className="mono" style={{ color: inspectedAgent.mistakes > 0 ? "var(--rose)" : undefined }}>
                    {inspectedAgent.mistakes} ({inspectedAgent.events > 0 ? `${Math.round((inspectedAgent.mistakes / inspectedAgent.events) * 100)}%` : "0%"})
                  </span>
                </div>
                <div style={{ marginTop: 8 }}>
                  <div className="mono" style={{ fontSize: 10.5, color: "var(--text-dim)", marginBottom: 6 }}>
                    MODEL BREAKDOWN
                  </div>
                  {(inspectedAgent.models || []).map((m) => (
                    <div key={m.model} className="inspector-kv" style={{ padding: "5px 0" }}>
                      <ModelBadge model={m.model} />
                      <span className="mono" style={{ fontSize: 11 }}>
                        {m.events} ev · {m.mistakes} err
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {inspectorTab === "coaching" && (
              <div style={{ maxHeight: 340, overflowY: "auto" }}>
                {coachingLoading ? (
                  <div className="list-row" style={{ fontSize: 12, color: "var(--text-dim)" }}>
                    Loading CTO coaching note...
                  </div>
                ) : (
                  <pre
                    className="mono"
                    style={{
                      fontSize: 11.5,
                      lineHeight: 1.5,
                      whiteSpace: "pre-wrap",
                      background: "var(--surface-2)",
                      padding: 10,
                      borderRadius: 8,
                      border: "1px solid var(--border)",
                      margin: 0,
                    }}
                  >
                    {coachingText}
                  </pre>
                )}
              </div>
            )}
          </div>
        )}
      </aside>
    </div>
  );
};

export const AnalyticsBento: React.FC<{
  scorecard: ScorecardAgent[];
  mistakes: MistakeItem[];
  events: EventItem[];
  overview: OverviewData | null;
  onSelectAgent: (ag: ScorecardAgent) => void;
}> = ({ scorecard, mistakes, events, overview, onSelectAgent }) => {
  const maxEvents = useMemo(
    () => Math.max(1, ...scorecard.map((s) => s.events || 0)),
    [scorecard]
  );

  const modelStats = useMemo(() => {
    const map = new Map<string, { events: number; mistakes: number }>();
    for (const ag of scorecard) {
      for (const m of ag.models || []) {
        const cur = map.get(m.model) || { events: 0, mistakes: 0 };
        cur.events += m.events || 0;
        cur.mistakes += m.mistakes || 0;
        map.set(m.model, cur);
      }
    }
    return Array.from(map.entries()).sort((a, b) => b[1].events - a[1].events);
  }, [scorecard]);

  const totalModelEv = useMemo(
    () => Math.max(1, modelStats.reduce((sum, [, v]) => sum + v.events, 0)),
    [modelStats]
  );

  // Build SVG Donut segments
  const donutSegments = useMemo(() => {
    const r = 42;
    const c = 2 * Math.PI * r;
    const palette = ["#15803D", "#D97706", "#2563EB", "#94A3B8"];
    let offset = 0;
    return modelStats.slice(0, 4).map(([name, st], idx) => {
      const frac = st.events / totalModelEv;
      const len = frac * c;
      const seg = {
        name,
        events: st.events,
        pct: Math.round(frac * 100),
        color: name.toLowerCase().includes("claude") || name.toLowerCase().includes("opus")
          ? "#15803D"
          : name.toLowerCase().includes("gemini")
            ? "#2563EB"
            : name.toLowerCase().includes("gpt")
              ? "#D97706"
              : palette[idx % palette.length],
        dasharray: `${len} ${c - len}`,
        dashoffset: -offset,
      };
      offset += len;
      return seg;
    });
  }, [modelStats, totalModelEv]);

  // Build daily Mistakes & Guardrail Blocks trend points from real timestamps
  const trendData = useMemo(() => {
    const byDay = new Map<string, { mistakes: number; blocks: number }>();
    for (const m of mistakes) {
      const d = (m.ts || "").slice(0, 10);
      if (!d) continue;
      const cur = byDay.get(d) || { mistakes: 0, blocks: 0 };
      cur.mistakes += 1;
      byDay.set(d, cur);
    }
    for (const e of events) {
      if (e.event_type === "guardrail_blocked") {
        const d = (e.ts || "").slice(0, 10);
        if (!d) continue;
        const cur = byDay.get(d) || { mistakes: 0, blocks: 0 };
        cur.blocks += 1;
        byDay.set(d, cur);
      }
    }
    return Array.from(byDay.entries())
      .sort((a, b) => a[0].localeCompare(b[0]))
      .slice(-7);
  }, [mistakes, events]);

  const maxTrendY = useMemo(
    () => Math.max(1, ...trendData.map(([, v]) => Math.max(v.mistakes, v.blocks))),
    [trendData]
  );

  const kpis = overview?.overview;
  const blocks = kpis?.guardrail_blocks ?? 0;
  const overrides = kpis?.enforcement_overrides ?? overview?.owner_activity?.total ?? 0;

  const toPolyline = (vals: number[], w: number, h: number, pad: number) => {
    if (vals.length === 0) return "";
    if (vals.length === 1) {
      const y = h - pad - (vals[0] / maxTrendY) * (h - pad * 2);
      return `${pad},${y} ${w - pad},${y}`;
    }
    return vals
      .map((v, i) => {
        const x = pad + (i / (vals.length - 1)) * (w - pad * 2);
        const y = h - pad - (v / maxTrendY) * (h - pad * 2);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  };

  return (
    <div className="charts-bento">
      {/* 1. Activity & Errors per Agent */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h2 className="panel-title">Activity &amp; Errors per Agent</h2>
            <p className="panel-sub">Recorded events vs mistakes by role</p>
          </div>
        </div>
        <div className="bar-chart-list">
          {scorecard.slice(0, 6).map((ag) => {
            const evPct = Math.round(((ag.events || 0) / maxEvents) * 100);
            const errPct = Math.min(100, Math.round(((ag.mistakes || 0) / maxEvents) * 100));
            return (
              <button
                key={ag.agent}
                type="button"
                className="bar-row-btn"
                onClick={() => onSelectAgent(ag)}
              >
                <span className="bar-row-label">{formatRoleName(ag.agent)}</span>
                <div className="bar-track">
                  <div className="bar-fill-primary" style={{ width: `${evPct}%` }} />
                  {errPct > 0 && (
                    <div className="bar-fill-danger" style={{ width: `${errPct}%` }} />
                  )}
                </div>
                <span className="mono bar-row-val">
                  {ag.events} ev{ag.mistakes > 0 ? ` · ${ag.mistakes} err` : ""}
                </span>
              </button>
            );
          })}
        </div>
      </section>

      {/* 2. Model Distribution (SVG Donut) */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h2 className="panel-title">Model Distribution</h2>
            <p className="panel-sub">Share of recorded runs across models</p>
          </div>
        </div>
        {donutSegments.length === 0 ? (
          <div className="list-row" style={{ color: "var(--text-dim)" }}>
            No model runs recorded yet.
          </div>
        ) : (
          <div className="donut-wrap">
            <div className="donut-svg-box">
              <svg width="112" height="112" viewBox="0 0 112 112">
                <circle
                  cx="56"
                  cy="56"
                  r="42"
                  fill="none"
                  stroke="var(--surface-2)"
                  strokeWidth="14"
                />
                {donutSegments.map((seg) => (
                  <circle
                    key={seg.name}
                    cx="56"
                    cy="56"
                    r="42"
                    fill="none"
                    stroke={seg.color}
                    strokeWidth="14"
                    strokeDasharray={seg.dasharray}
                    strokeDashoffset={seg.dashoffset}
                    transform="rotate(-90 56 56)"
                  />
                ))}
              </svg>
              <div className="donut-center mono">
                <strong>{donutSegments[0]?.pct ?? 0}%</strong>
                <span>{totalModelEv} ev</span>
              </div>
            </div>
            <div className="donut-legend">
              {donutSegments.map((seg) => (
                <div key={seg.name} className="donut-legend-row">
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                    <span
                      style={{
                        width: 8,
                        height: 8,
                        borderRadius: 999,
                        background: seg.color,
                        display: "inline-block",
                      }}
                    />
                    <span className="mono" style={{ fontSize: 11.5 }}>{seg.name}</span>
                  </span>
                  <span className="mono" style={{ fontSize: 11.5, color: "var(--text-dim)" }}>
                    {seg.pct}%
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* 3. Mistakes & Guardrails Trend */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h2 className="panel-title">Mistakes &amp; Guardrails</h2>
            <p className="panel-sub">
              {mistakes.length} mistakes · {blocks} blocks · {overrides} overrides
            </p>
          </div>
        </div>
        {trendData.length === 0 ? (
          <div className="list-row" style={{ color: "var(--text-dim)" }}>
            No dated mistake or guardrail events yet.
          </div>
        ) : (
          <div>
            <svg width="100%" height="118" viewBox="0 0 320 118" style={{ overflow: "visible" }}>
              <line x1="16" y1="20" x2="304" y2="20" stroke="var(--border)" strokeDasharray="3 3" />
              <line x1="16" y1="58" x2="304" y2="58" stroke="var(--border)" strokeDasharray="3 3" />
              <line x1="16" y1="96" x2="304" y2="96" stroke="var(--border)" />
              <polyline
                fill="none"
                stroke="#D97706"
                strokeWidth="2.2"
                points={toPolyline(
                  trendData.map(([, v]) => v.blocks),
                  320,
                  112,
                  16
                )}
              />
              <polyline
                fill="none"
                stroke="#DC2626"
                strokeWidth="2.2"
                points={toPolyline(
                  trendData.map(([, v]) => v.mistakes),
                  320,
                  112,
                  16
                )}
              />
            </svg>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5 }} className="mono">
              <span style={{ color: "var(--text-dim)" }}>{trendData[0]?.[0]}</span>
              <span style={{ display: "inline-flex", gap: 10 }}>
                <span style={{ color: "#DC2626" }}>● Mistakes</span>
                <span style={{ color: "#D97706" }}>● Guardrails</span>
              </span>
              <span style={{ color: "var(--text-dim)" }}>{trendData[trendData.length - 1]?.[0]}</span>
            </div>
          </div>
        )}
      </section>
    </div>
  );
};
