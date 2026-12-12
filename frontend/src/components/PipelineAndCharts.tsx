import React, { useMemo } from "react";
import { MistakeItem, OverviewData, ScorecardAgent } from "../types";
import { formatRoleName, ModelBadge, RoleAvatar } from "./Avatars";

const PIPELINE_ORDER = [
  "architect",
  "builder",
  "tester",
  "reviewer",
  "cto",
  "deployer",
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

  const nodes = useMemo(() => {
    const out: {
      key: string;
      label: string;
      status: string;
      sub: string;
      agent?: ScorecardAgent;
    }[] = [
      {
        key: "owner",
        label: "CEO Inbox",
        status: inboxCount > 0 ? "waiting" : "idle",
        sub: `${inboxCount} queued requirements`,
      },
    ];
    for (const role of PIPELINE_ORDER) {
      const ag = byRole.get(role);
      const done = ag ? (ag.tasks_done ?? ag.completed_week ?? ag.done_count ?? 0) : 0;
      const err = ag?.mistakes ?? 0;
      out.push({
        key: role,
        label: formatRoleName(role),
        status: ag?.status || "idle",
        sub: ag ? `${ag.events} ev · ${done} done · ${err} err` : "0 events",
        agent: ag,
      });
    }
    return out;
  }, [byRole, inboxCount]);

  return (
    <section className="panel pipeline-panel">
      <div className="panel-header">
        <div>
          <h2 className="panel-title">Live Agent Execution Flow</h2>
          <p className="panel-sub">
            Top-to-bottom workflow with live status lighting · Click any orb to inspect
          </p>
        </div>
        <span className="pill pill-green mono">Top → Bottom</span>
      </div>

      <div className="pipeline-chain">
        {nodes.map((node, idx) => {
          const st = node.status;
          const isLit = st === "working" || st === "waiting";
          return (
            <React.Fragment key={node.key}>
              <button
                type="button"
                className={`pipeline-node ${st}`}
                disabled={!node.agent}
                onClick={() => node.agent && onSelectAgent(node.agent)}
              >
                <div className={`orb-ring ${st}`}>
                  <div className="orb-core">
                    <RoleAvatar role={node.key} size="sm" status={st} />
                    <span className="orb-name">{node.label}</span>
                  </div>
                </div>
                <div className="pipeline-node-meta">
                  <span className={`pill mono ${st === "working" ? "pill-green" : st === "waiting" ? "pill-amber" : st === "blocked" || st === "failed" ? "pill-rose" : ""}`}>
                    {st}
                  </span>
                  <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                    {node.sub}
                  </span>
                </div>
              </button>
              {idx < nodes.length - 1 && (
                <div className={`flow-connector ${isLit ? "lit" : ""}`} aria-hidden="true">
                  <span className="flow-beam" />
                </div>
              )}
            </React.Fragment>
          );
        })}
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
