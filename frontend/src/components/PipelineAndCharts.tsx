import React, { useMemo } from "react";
import { MistakeItem, OverviewData, ScorecardAgent } from "../types";
import { formatRoleName, ModelBadge, RoleAvatar } from "./Avatars";

const EXEC_TEAM = [
  "architect",
  "builder",
  "reviewer",
  "tester",
  "security",
  "deployer",
  "orchestrator",
  "verifier",
  "ui-ux",
  "docs",
];

const ORB_ACCENT: Record<string, { color: string; bg: string; glow: string }> = {
  owner: { color: "var(--amber)", bg: "var(--am-bg)", glow: "rgba(217, 119, 6, 0.22)" },
  cto: { color: "var(--amber)", bg: "var(--am-bg)", glow: "rgba(217, 119, 6, 0.22)" },
  "product-manager": { color: "var(--secondary)", bg: "var(--sec-bg)", glow: "rgba(180, 83, 9, 0.2)" },
  manager: { color: "var(--secondary)", bg: "var(--sec-bg)", glow: "rgba(180, 83, 9, 0.2)" },
  "market-analyst": { color: "var(--info)", bg: "var(--in-bg)", glow: "rgba(37, 99, 235, 0.22)" },
  "sales-marketing": { color: "var(--amber)", bg: "var(--am-bg)", glow: "rgba(217, 119, 6, 0.2)" },
  architect: { color: "var(--secondary)", bg: "var(--sec-bg)", glow: "rgba(180, 83, 9, 0.2)" },
  builder: { color: "var(--accent)", bg: "var(--accent-bg)", glow: "rgba(21, 128, 61, 0.26)" },
  reviewer: { color: "var(--accent)", bg: "var(--accent-bg)", glow: "rgba(21, 128, 61, 0.24)" },
  tester: { color: "var(--accent)", bg: "var(--accent-bg)", glow: "rgba(21, 128, 61, 0.24)" },
  security: { color: "var(--rose)", bg: "var(--ro-bg)", glow: "rgba(220, 38, 38, 0.22)" },
  deployer: { color: "var(--info)", bg: "var(--in-bg)", glow: "rgba(37, 99, 235, 0.22)" },
  orchestrator: { color: "var(--info)", bg: "var(--in-bg)", glow: "rgba(37, 99, 235, 0.2)" },
  verifier: { color: "var(--accent)", bg: "var(--accent-bg)", glow: "rgba(21, 128, 61, 0.24)" },
  "ui-ux": { color: "var(--amber)", bg: "var(--am-bg)", glow: "rgba(217, 119, 6, 0.2)" },
  docs: { color: "var(--text-dim)", bg: "var(--surface-2)", glow: "rgba(115, 115, 115, 0.16)" },
};

export const AgentFlowPipeline: React.FC<{
  scorecard: ScorecardAgent[];
  inboxCount: number;
  statusFilter: string;
  onStatusFilterChange: (f: string) => void;
  statusCounts: { working: number; waiting: number; blocked: number; idle: number };
  onSelectAgent: (ag: ScorecardAgent) => void;
}> = ({
  scorecard,
  inboxCount,
  statusFilter,
  onStatusFilterChange,
  statusCounts,
  onSelectAgent,
}) => {
  const byRole = useMemo(() => {
    const m = new Map<string, ScorecardAgent>();
    for (const a of scorecard) {
      m.set(a.agent.toLowerCase(), a);
    }
    return m;
  }, [scorecard]);

  const anyWorking = statusCounts.working > 0;

  const renderOrb = (roleKey: string, label: string, subtitle?: string) => {
    const ag = byRole.get(roleKey);
    const st =
      roleKey === "owner" ? (inboxCount > 0 ? "waiting" : "idle") : ag?.status || "idle";
    const done = ag ? (ag.tasks_done ?? ag.completed_week ?? ag.done_count ?? 0) : 0;
    const pend = ag?.pending_count ?? 0;
    const err = ag?.mistakes ?? 0;
    const passText =
      ag?.first_pass_pct !== null && ag?.first_pass_pct !== undefined
        ? `${ag.first_pass_pct}% pass`
        : "— pass";
    const accent = ORB_ACCENT[roleKey] || ORB_ACCENT.builder;
    const dimmed =
      statusFilter !== "all" &&
      (roleKey === "owner" ? st !== statusFilter : !ag || st !== statusFilter);

    const statusBadgeClass =
      st === "working"
        ? "pill-green"
        : st === "waiting"
          ? "pill-amber"
          : st === "blocked" || st === "failed"
            ? "pill-rose"
            : "";

    const statusDot =
      st === "working" ? "●" : st === "waiting" ? "◐" : st === "blocked" || st === "failed" ? "■" : "○";
    const statusLabel = st.charAt(0).toUpperCase() + st.slice(1);

    return (
      <button
        key={roleKey}
        type="button"
        className={`org-orb-btn ${st}${dimmed ? " dimmed" : ""}`}
        disabled={!ag}
        onClick={() => ag && onSelectAgent(ag)}
        title={ag ? `Click to inspect ${label}` : label}
        style={
          {
            "--orb-color": accent.color,
            "--orb-bg": accent.bg,
            "--orb-glow": accent.glow,
          } as React.CSSProperties
        }
      >
        <div className={`orb-ring ${st}`}>
          <div className="orb-core">
            <RoleAvatar role={roleKey} size="md" status={st} />
            <span className="orb-name">{label}</span>
          </div>
        </div>

        <div className="orb-meta-card">
          <div className="orb-meta-top">
            <span className={`pill mono ${statusBadgeClass}`} style={{ padding: "1px 6px", fontSize: 10 }}>
              {statusDot} {statusLabel}
            </span>
            {roleKey !== "owner" && (
              <span className="mono" style={{ fontSize: 10, color: "var(--text-dim)" }}>
                {passText}
              </span>
            )}
          </div>

          {roleKey === "owner" ? (
            <div className="orb-meta-stats mono">{subtitle || `${inboxCount} inbox · final say`}</div>
          ) : (
            <div className="orb-meta-stats mono">
              <span>Done: {done}</span>
              <span>Pend: {pend}</span>
              <span className={err > 0 ? "orb-err-val" : ""}>Err: {err}</span>
            </div>
          )}

          {ag && ag.models && ag.models.length > 0 && (
            <div className="orb-meta-models">
              {ag.models.slice(0, 2).map((m) => (
                <span
                  key={m.model}
                  style={{ display: "inline-flex", alignItems: "center", gap: 3 }}
                >
                  <ModelBadge model={m.model} />
                  <span className="mono" style={{ fontSize: 9.5, color: "var(--text-dim)" }}>
                    ({m.events})
                  </span>
                </span>
              ))}
              {ag.models.length > 2 && (
                <span className="mono" style={{ fontSize: 10, color: "var(--text-dim)" }}>
                  +{ag.models.length - 2}
                </span>
              )}
            </div>
          )}
        </div>
      </button>
    );
  };

  return (
    <section className="panel pipeline-panel">
      <div className="panel-header">
        <div>
          <h2 className="panel-title">AgentKit Org &amp; Live Execution Flow</h2>
          <p className="panel-sub">
            Live team hierarchy, statuses &amp; model usage · Click any role for timeline &amp; coaching
          </p>
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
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

      <div className="org-tree">
        {/* Level 1: You (Owner / CEO) */}
        <div className="org-level">
          {renderOrb("owner", "CEO (You)", `${inboxCount} inbox · final say`)}
        </div>

        <div className={`org-stem ${anyWorking || inboxCount > 0 ? "lit" : "lit"}`}>
          <span className="flow-beam" />
        </div>
        <div className="org-branch-bar" style={{ maxWidth: 460 }} />

        {/* Level 2: CTO & Product Manager */}
        <div className="org-level org-two-col">
          <div className="org-branch-col">
            {renderOrb("cto", "CTO")}
            <div className={`org-stem ${anyWorking ? "lit" : ""}`}>
              <span className="flow-beam" />
            </div>
            {renderOrb("manager", "Eng Manager")}
          </div>

          <div className="org-branch-col">
            {renderOrb("product-manager", "Product Manager")}
            <div className={`org-stem ${anyWorking ? "lit" : ""}`}>
              <span className="flow-beam" />
            </div>
            <div className="org-sub-pair">
              {renderOrb("market-analyst", "Market Analyst")}
              {renderOrb("sales-marketing", "Sales & Mktg")}
            </div>
          </div>
        </div>

        <div className="org-stem lit"><span className="flow-beam" /></div>
        <div className="org-branch-bar" />

        {/* Level 4: Execution, Ops & Quality Specialists under Eng Manager */}
        <div className="org-exec-row">
          {EXEC_TEAM.map((role) => renderOrb(role, formatRoleName(role)))}
        </div>
      </div>
    </section>
  );
};

export const AnalyticsBento: React.FC<{
  scorecard: ScorecardAgent[];
  mistakes: MistakeItem[];
  overview: OverviewData | null;
  onSelectAgent: (ag: ScorecardAgent) => void;
}> = ({ scorecard, mistakes, overview, onSelectAgent }) => {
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

  const maxModelEv = useMemo(
    () => Math.max(1, ...modelStats.map(([, v]) => v.events)),
    [modelStats]
  );

  const mistakeCats = useMemo(() => {
    const map = new Map<string, number>();
    for (const m of mistakes) {
      map.set(m.category, (map.get(m.category) || 0) + 1);
    }
    return Array.from(map.entries()).sort((a, b) => b[1] - a[1]);
  }, [mistakes]);

  const maxCat = useMemo(
    () => Math.max(1, ...mistakeCats.map(([, c]) => c)),
    [mistakeCats]
  );

  const kpis = overview?.overview;
  const blocks = kpis?.guardrail_blocks ?? 0;
  const overrides = kpis?.enforcement_overrides ?? overview?.owner_activity?.total ?? 0;
  const maxGuard = Math.max(1, blocks, overrides);

  return (
    <div className="charts-bento">
      <section className="panel">
        <div className="panel-header">
          <div>
            <h2 className="panel-title">Activity &amp; Errors per Agent</h2>
            <p className="panel-sub">Recorded events vs mistakes by role</p>
          </div>
        </div>
        <div className="bar-chart-list">
          {scorecard.slice(0, 7).map((ag) => {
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

      <section className="panel">
        <div className="panel-header">
          <div>
            <h2 className="panel-title">Model Distribution</h2>
            <p className="panel-sub">Runs &amp; errors across providers</p>
          </div>
        </div>
        <div className="bar-chart-list">
          {modelStats.length === 0 ? (
            <div className="list-row" style={{ color: "var(--text-dim)" }}>
              No model runs recorded yet.
            </div>
          ) : (
            modelStats.map(([name, st]) => (
              <div key={name} className="bar-row-static">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
                  <ModelBadge model={name} />
                  <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                    {st.events} ev · {st.mistakes} err
                  </span>
                </div>
                <div className="bar-track">
                  <div
                    className={
                      name.toLowerCase().includes("gemini")
                        ? "bar-fill-info"
                        : name.toLowerCase().includes("claude") || name.toLowerCase().includes("opus")
                          ? "bar-fill-warn"
                          : "bar-fill-muted"
                    }
                    style={{ width: `${Math.round((st.events / maxModelEv) * 100)}%` }}
                  />
                </div>
              </div>
            ))
          )}
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <div>
            <h2 className="panel-title">Mistakes &amp; Guardrails</h2>
            <p className="panel-sub">Categories &amp; enforcement balance</p>
          </div>
        </div>
        <div className="bar-chart-list">
          {mistakeCats.slice(0, 4).map(([cat, cnt]) => (
            <div key={cat} className="bar-row-static">
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, marginBottom: 4 }}>
                <span className="mono">{cat}</span>
                <span className="mono" style={{ color: "var(--rose)" }}>{cnt}</span>
              </div>
              <div className="bar-track">
                <div className="bar-fill-danger" style={{ width: `${Math.round((cnt / maxCat) * 100)}%` }} />
              </div>
            </div>
          ))}
          <div className="bar-row-static" style={{ marginTop: 6 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, marginBottom: 4 }}>
              <span className="mono">Guardrail Blocks vs Owner Actions</span>
              <span className="mono">{blocks} / {overrides}</span>
            </div>
            <div className="bar-track" style={{ display: "flex", gap: 3 }}>
              <div className="bar-fill-danger" style={{ width: `${Math.round((blocks / maxGuard) * 50)}%` }} />
              <div className="bar-fill-warn" style={{ width: `${Math.round((overrides / maxGuard) * 50)}%` }} />
            </div>
          </div>
        </div>
      </section>
    </div>
  );
};
