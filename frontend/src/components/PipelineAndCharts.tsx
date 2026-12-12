import React, { useMemo } from "react";
import { MistakeItem, OverviewData, ScorecardAgent } from "../types";
import { formatRoleName, ModelBadge, RoleAvatar } from "./Avatars";

const EXEC_TEAM = [
  "architect",
  "builder",
  "reviewer",
  "tester",
  "security",
  "ui-ux",
  "docs",
  "verifier",
];

export const AgentFlowPipeline: React.FC<{
  scorecard: ScorecardAgent[];
  inboxCount: number;
  onSelectAgent: (ag: ScorecardAgent) => void;
}> = ({ scorecard, inboxCount, onSelectAgent }) => {
  const byRole = useMemo(() => {
    const m = new Map<string, ScorecardAgent>();
    for (const a of scorecard) {
      m.set(a.agent.toLowerCase(), a);
    }
    return m;
  }, [scorecard]);

  const renderOrb = (roleKey: string, label: string, subtitle?: string) => {
    const ag = byRole.get(roleKey);
    const st =
      roleKey === "owner" ? (inboxCount > 0 ? "waiting" : "idle") : ag?.status || "idle";
    const done = ag ? (ag.tasks_done ?? ag.completed_week ?? ag.done_count ?? 0) : 0;
    const err = ag?.mistakes ?? 0;
    const statLine =
      roleKey === "owner"
        ? `${inboxCount} queued`
        : ag
          ? `${ag.events} ev · ${done} done${err > 0 ? ` · ${err} err` : ""}`
          : "0 ev";

    return (
      <button
        key={roleKey}
        type="button"
        className={`org-orb-btn ${st}`}
        disabled={!ag}
        onClick={() => ag && onSelectAgent(ag)}
        title={ag ? `Click to inspect ${label}` : label}
      >
        <div className={`orb-ring ${st}`}>
          <div className="orb-core">
            <RoleAvatar role={roleKey} size="sm" status={st} />
            <span className="orb-name">{label}</span>
          </div>
        </div>
        <span className="org-orb-stat mono">{subtitle || statLine}</span>
      </button>
    );
  };

  return (
    <section className="panel pipeline-panel">
      <div className="panel-header">
        <div>
          <h2 className="panel-title">AgentKit Org &amp; Live Execution Flow</h2>
          <p className="panel-sub">
            Top-to-bottom hierarchy with live circular lighting · Click any agent orb to inspect
          </p>
        </div>
        <span className="pill pill-green mono">Live Org Flow</span>
      </div>

      <div className="org-tree">
        {/* Level 1: You (Owner / CEO) */}
        <div className="org-level">
          {renderOrb("owner", "CEO (You)", `${inboxCount} inbox · final say`)}
        </div>

        <div className="org-stem lit"><span className="flow-beam" /></div>
        <div className="org-branch-bar" style={{ maxWidth: 420 }} />

        {/* Level 2: CTO & Product Manager */}
        <div className="org-level org-two-col">
          <div className="org-branch-col">
            {renderOrb("cto", "CTO")}
            <div className="org-stem"><span className="flow-beam" /></div>
            {renderOrb("manager", "Eng Manager")}
          </div>

          <div className="org-branch-col">
            {renderOrb("product-manager", "Product Mgr")}
            <div className="org-stem"><span className="flow-beam" /></div>
            <div className="org-sub-pair">
              {renderOrb("market-analyst", "Market Analyst")}
              {renderOrb("sales-marketing", "Sales & Mktg")}
            </div>
          </div>
        </div>

        <div className="org-stem lit"><span className="flow-beam" /></div>
        <div className="org-branch-bar" />

        {/* Level 4: Execution & Quality Specialists under Eng Manager */}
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
