import React from "react";
import { ScorecardAgent } from "../types";
import { formatRoleName, ModelBadge, RoleAvatar } from "./Avatars";

const STATUS_META: Record<string, { label: string; cls: string }> = {
  working: { label: "● Working", cls: "pill-green" },
  waiting: { label: "◐ Waiting", cls: "pill-amber" },
  blocked: { label: "■ Blocked", cls: "pill-rose" },
  failed: { label: "✕ Failed", cls: "pill-rose" },
  stale: { label: "◌ Stale", cls: "pill-rose" },
  idle: { label: "○ Idle", cls: "" },
};

export const AgentCard: React.FC<{
  agent: ScorecardAgent;
  onSelect: (a: ScorecardAgent) => void;
}> = ({ agent, onSelect }) => {
  const st = STATUS_META[agent.status] || STATUS_META.idle;
  const doneTotal = agent.tasks_done ?? agent.completed_week ?? agent.done_7d ?? agent.done_count ?? 0;
  const passLabel =
    doneTotal < 5 || agent.first_pass_pct === null
      ? "— pass"
      : `${agent.first_pass_pct}% pass`;
  const passCls =
    doneTotal < 5 || agent.first_pass_pct === null
      ? ""
      : agent.first_pass_pct >= 70
        ? "pill-green"
        : "pill-rose";

  return (
    <button
      type="button"
      className={`agent-card ${agent.status}`}
      onClick={() => onSelect(agent)}
    >
      <div className="agent-card-top">
        <div className="agent-id-box">
          <RoleAvatar role={agent.agent} status={agent.status} />
          <div>
            <div className="agent-name">
              {agent.label || formatRoleName(agent.agent)}
            </div>
            <div className="agent-status-line">
              <span className={`pill ${st.cls}`}>
                {agent.status === "working" && (
                  <span className="wave-bars" aria-hidden="true">
                    <span />
                    <span />
                    <span />
                  </span>
                )}
                {st.label}
                {agent.status_duration ? ` · ${agent.status_duration}` : ""}
              </span>
            </div>
          </div>
        </div>
        <span className={`pill mono ${passCls}`}>{passLabel}</span>
      </div>

      <div className="agent-meta-row">
        <span className="pill mono">Done: {doneTotal}</span>
        <span className="pill mono">Pending: {agent.pending_count}</span>
        <span className={`pill mono ${agent.mistakes > 0 ? "pill-rose" : ""}`}>
          Err: {agent.mistakes}
        </span>
        {agent.current_task && agent.current_task !== "—" && (
          <span className="pill mono">{agent.current_task}</span>
        )}
      </div>

      <div className="model-list">
        {(agent.models && agent.models.length > 0
          ? agent.models
          : [{ model: "unrecorded", events: agent.events, mistakes: agent.mistakes, tokens_recorded: null }]
        ).map((m) => (
          <span key={m.model} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
            <ModelBadge model={m.model} />
            <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
              ({m.events})
            </span>
          </span>
        ))}
      </div>
    </button>
  );
};
