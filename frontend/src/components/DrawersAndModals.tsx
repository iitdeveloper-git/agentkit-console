import React, { useEffect, useState } from "react";
import { ExternalLink, RefreshCw, X } from "lucide-react";
import { apiGet, apiPost } from "../api";
import {
  EventItem,
  GitHubStatus,
  HQIntakeOptions,
  InboxItem,
  MistakeItem,
  ProjectInfo,
  ScorecardAgent,
  TaskItem,
  TokenItem,
} from "../types";
import { formatRoleName, ModelBadge, RoleAvatar } from "./Avatars";

export const AgentDrawer: React.FC<{
  agent: ScorecardAgent | null;
  repoFilter?: string;
  onClose: () => void;
}> = ({ agent, repoFilter, onClose }) => {
  const [events, setEvents] = useState<EventItem[]>([]);
  const [mistakes, setMistakes] = useState<MistakeItem[]>([]);
  const [coachingText, setCoachingText] = useState("");

  useEffect(() => {
    if (!agent) return;
    const rq = repoFilter ? `&repo=${encodeURIComponent(repoFilter)}` : "";
    apiGet<{ events: EventItem[] }>(`/api/events?role=${encodeURIComponent(agent.agent)}&limit=20${rq}`)
      .then((d) => setEvents(d.events || []))
      .catch(() => setEvents([]));
    apiGet<{ mistakes: MistakeItem[] }>(`/api/mistakes?role=${encodeURIComponent(agent.agent)}${rq}`)
      .then((d) => setMistakes(d.mistakes || []))
      .catch(() => setMistakes([]));
    apiGet<{ content: string }>(
      `/api/coaching?repo=${encodeURIComponent(repoFilter || "sendrin")}&role=${encodeURIComponent(agent.agent)}`
    )
      .then((d) => setCoachingText(d.content || ""))
      .catch(() => setCoachingText(""));
  }, [agent, repoFilter]);

  if (!agent) return null;

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <RoleAvatar role={agent.agent} status={agent.status} />
            <div>
              <div style={{ fontWeight: 700, fontSize: 16 }}>
                {agent.label || formatRoleName(agent.agent)}
              </div>
              <div className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                {agent.events} events · {agent.mistakes} mistakes
              </div>
            </div>
          </div>
          <button type="button" className="btn" onClick={onClose}>
            <X size={14} />
          </button>
        </div>

        {(agent.coaching_note || coachingText) && (
          <div
            style={{
              background: "var(--am-bg)",
              border: "1px solid var(--am-brd)",
              borderRadius: 10,
              padding: 12,
            }}
          >
            <div className="mono" style={{ fontSize: 10, fontWeight: 600, color: "var(--secondary)" }}>
              CTO COACHING NOTE
            </div>
            <pre style={{ fontSize: 12, marginTop: 4, whiteSpace: "pre-wrap", fontFamily: "inherit", margin: "4px 0 0" }}>
              {coachingText || agent.coaching_note}
            </pre>
          </div>
        )}

        <div>
          <span className="field-label mono">MISTAKES ({mistakes.length})</span>
          <div className="list-stack">
            {mistakes.length === 0 ? (
              <div className="list-row" style={{ color: "var(--text-dim)" }}>
                No mistakes recorded for this role.
              </div>
            ) : (
              mistakes.map((m, idx) => (
                <div
                  key={m.mistake_id || m.id || idx}
                  className="list-row"
                  style={{ flexDirection: "column", alignItems: "flex-start", background: "var(--ro-bg)", borderColor: "var(--ro-brd)" }}
                >
                  <div style={{ display: "flex", gap: 6, width: "100%", justifyContent: "space-between", flexWrap: "wrap" }}>
                    <span className="pill pill-rose mono">{m.category}</span>
                    <div style={{ display: "flex", gap: 4 }}>
                      {m.severity && <span className="pill pill-amber mono">{m.severity}</span>}
                      {m.caught_by && <span className="pill mono">caught: {m.caught_by}</span>}
                    </div>
                  </div>
                  <div style={{ fontSize: 12, marginTop: 6 }}>
                    {m.description || m.summary || "—"}
                  </div>
                  {m.check_added && (
                    <div style={{ fontSize: 11, color: "var(--accent)", marginTop: 4 }}>
                      <strong>Check added:</strong> {m.check_added}
                    </div>
                  )}
                  {m.files && m.files.length > 0 && (
                    <div className="mono" style={{ fontSize: 10, color: "var(--text-dim)", marginTop: 4 }}>
                      {m.files.join(", ")}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>

        <div>
          <span className="field-label mono">MODELS USED</span>
          <div className="list-stack">
            {(agent.models || []).map((m) => (
              <div key={m.model} className="list-row">
                <ModelBadge model={m.model} />
                <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
                  {m.events} ev · {m.mistakes} err
                </span>
              </div>
            ))}
          </div>
        </div>

        <div>
          <span className="field-label mono">RECENT EVENTS</span>
          <div className="list-stack">
            {events.length === 0 ? (
              <div className="list-row" style={{ color: "var(--text-dim)" }}>
                No recent events recorded for this role.
              </div>
            ) : (
              events.map((ev) => (
                <div key={ev.event_id} className="list-row" style={{ flexDirection: "column", alignItems: "flex-start" }}>
                  <div style={{ display: "flex", gap: 6, width: "100%", justifyContent: "space-between" }}>
                    <span className="pill mono">{ev.event_type}</span>
                    <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
                      {ev.ts?.slice(11, 19) || ""}
                    </span>
                  </div>
                  <div style={{ fontSize: 12, marginTop: 4 }}>
                    {ev.summary || ev.task_id || "—"}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export const TaskDrawer: React.FC<{
  task: TaskItem | null;
  onClose: () => void;
}> = ({ task, onClose }) => {
  if (!task) return null;

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span className="pill pill-amber mono">
            {task.task_id}
            {task.pr_number ? ` · PR #${task.pr_number}` : ""}
          </span>
          <button type="button" className="btn" onClick={onClose}>
            <X size={14} />
          </button>
        </div>

        <h3 style={{ margin: 0, fontSize: 17 }}>{task.title || task.task_id}</h3>
        {task.summary && (
          <p style={{ margin: 0, fontSize: 12, color: "var(--text-muted)" }}>{task.summary}</p>
        )}

        <div className="list-stack">
          <div className="list-row">
            <span style={{ color: "var(--text-dim)" }}>Project</span>
            <span className="mono">{task.product_name || task.repo}</span>
          </div>
          <div className="list-row">
            <span style={{ color: "var(--text-dim)" }}>Owner Role</span>
            <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              <RoleAvatar role={task.owner_agent || "builder"} size="sm" />
              {formatRoleName(task.owner_agent || "builder")}
            </span>
          </div>
          <div className="list-row">
            <span style={{ color: "var(--text-dim)" }}>Risk</span>
            <span className={`pill mono ${task.risk === "High" || task.risk === "Critical" ? "pill-amber" : ""}`}>
              {task.risk || "Medium"}
            </span>
          </div>
          {task.ci_status && (
            <div className="list-row">
              <span style={{ color: "var(--text-dim)" }}>CI Checks</span>
              <span className="pill pill-green mono">{task.ci_status}</span>
            </div>
          )}
          {task.head_sha && (
            <div className="list-row">
              <span style={{ color: "var(--text-dim)" }}>Head SHA</span>
              <span className="mono">{task.head_sha.slice(0, 7)}</span>
            </div>
          )}
        </div>

        {task.pr_url && (
          <a
            href={task.pr_url}
            target="_blank"
            rel="noreferrer"
            className="btn btn-primary"
            style={{ justifyContent: "center", textDecoration: "none" }}
          >
            Review &amp; Approve on GitHub <ExternalLink size={14} />
          </a>
        )}
      </div>
    </div>
  );
};

export const CeoRequestModal: React.FC<{
  open: boolean;
  projects: ProjectInfo[];
  onClose: () => void;
  onCreated: (message?: string) => void;
}> = ({ open, projects, onClose, onCreated }) => {
  const [repoId, setRepoId] = useState(projects[0]?.repo_id || "sendrin");
  const [title, setTitle] = useState("");
  const [priority, setPriority] = useState("high");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");
  const [hqOptions, setHqOptions] = useState<HQIntakeOptions | null>(null);
  const [hqLoading, setHqLoading] = useState(false);
  const [placement, setPlacement] = useState<"backlog" | "current" | "future">("backlog");
  const [sprintId, setSprintId] = useState("");
  const [owner, setOwner] = useState("");
  const [requestId, setRequestId] = useState(() => crypto.randomUUID());
  const [internalOnly, setInternalOnly] = useState(false);

  useEffect(() => {
    if (!open) return;
    let cancel = false;
    setHqLoading(true);
    setHqOptions(null);
    setErr("");
    apiGet<HQIntakeOptions>("/api/hq/intake-options")
      .then((opts) => { if (!cancel) { setHqOptions(opts); setOwner(opts.owners[0] || ""); } })
      .catch((e) => { if (!cancel) setErr(e instanceof Error ? e.message : "HQ intake options unavailable"); })
      .finally(() => { if (!cancel) setHqLoading(false); });
    return () => { cancel = true; };
  }, [open]);

  useEffect(() => {
    if (projects.length > 0 && !projects.some((p) => p.repo_id === repoId)) {
      setRepoId(projects[0].repo_id);
    }
  }, [projects, repoId]);

  if (!open) return null;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !description.trim() || !hqOptions || hqLoading) return;
    if (hqOptions.enabled && (!internalOnly || !owner || (placement !== "backlog" && !sprintId && !(hqOptions.registration_mode === "agent" && placement === "current")))) return;
    setSaving(true);
    setErr("");
    try {
      const result = await apiPost<{item: InboxItem}>("/api/inbox", {
        repo_id: repoId,
        title: title.trim(),
        requirement: description.trim(),
        priority,
        ...(hqOptions.enabled ? { request_id: requestId, placement, sprint_id: sprintId, owner, internal_only: internalOnly } : {}),
      }, hqOptions.enabled ? 120000 : 15000);
      const item = result.item;
      if (item.hq_registration && item.hq_registration.registration_status === "failed") {
        onCreated("Registration blocked; nothing dispatched");
        setErr(item.status_note || "Registration failed. Retry with the same request.");
        return;
      }
      setTitle("");
      setDescription("");
      setRequestId(crypto.randomUUID());
      setPlacement("backlog");
      setSprintId("");
      setInternalOnly(false);
      onCreated(item.hq_registration?.registration_mode === "agent" ? "Request routed — awaiting receiving-agent registration" : item.status === "queued" ? "Task queued for AgentKit pickup" : "Task registered and parked");
      onClose();
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Failed to create request");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form className="modal-card" onClick={(e) => e.stopPropagation()} onSubmit={submit}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h3 style={{ margin: 0, fontSize: 18 }}>Post New CEO Requirement</h3>
          <button type="button" className="btn" onClick={onClose}>
            <X size={14} />
          </button>
        </div>

        <div>
          <label className="field-label mono">TARGET PROJECT</label>
          <select
            className="select-ctrl"
            style={{ width: "100%" }}
            value={repoId}
            onChange={(e) => setRepoId(e.target.value)}
          >
            {projects.map((p) => (
              <option key={p.repo_id} value={p.repo_id}>
                {p.product_name || p.display_name} ({p.repo_id})
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="field-label mono">REQUIREMENT TITLE</label>
          <input
            className="input-ctrl"
            placeholder="e.g. Add Stripe webhook idempotency & dead-letter alert"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
          />
        </div>

        <div>
          <label className="field-label mono">PRIORITY</label>
          <select
            className="select-ctrl"
            style={{ width: "100%" }}
            value={priority}
            onChange={(e) => setPriority(e.target.value)}
          >
            <option value="urgent">Urgent / Critical</option>
            <option value="high">High</option>
            <option value="normal">Normal</option>
            <option value="low">Low</option>
          </select>
        </div>

        {hqLoading && <div className="pill mono">Loading authorized HQ sprint options…</div>}
        {hqOptions?.enabled && (
          <>
            <div>
              <label className="field-label mono">HQ PLACEMENT</label>
              <select className="select-ctrl" style={{width: "100%"}} value={placement}
                onChange={(e) => { setPlacement(e.target.value as typeof placement); setSprintId(""); }}>
                <option value="backlog">Backlog — register, do not dispatch</option>
                <option value="current">Current sprint — eligible for dispatch</option>
                <option value="future">Future sprint — register, do not dispatch</option>
              </select>
            </div>
            {placement !== "backlog" && hqOptions.registration_mode !== "agent" && <div>
              <label className="field-label mono">JIRA SPRINT</label>
              <select required className="select-ctrl" style={{width:"100%"}} value={sprintId}
                onChange={(e) => setSprintId(e.target.value)}>
                <option value="">Select an eligible sprint…</option>
                {hqOptions.sprints.filter((s) => s.state === (placement === "current" ? "active" : "future"))
                  .map((s) => <option value={s.id} key={s.id}>{s.name}</option>)}
              </select>
            </div>}
            {hqOptions.registration_mode === "agent" && placement === "future" && <div>
              <label className="field-label mono">FUTURE JIRA SPRINT ID</label>
              <input required inputMode="numeric" pattern="[0-9]+" className="input-ctrl" value={sprintId}
                onChange={(e) => setSprintId(e.target.value)} />
              <p className="page-head-sub">Receiving AI verifies the selected future sprint.</p>
            </div>}
            {hqOptions.registration_mode === "agent" && placement === "current" &&
              <p className="page-head-sub">Receiving AI resolves the active Jira sprint with its own access.</p>}
            <div>
              <label className="field-label mono">HQ TASK OWNER</label>
              <select required className="select-ctrl" style={{width:"100%"}} value={owner}
                onChange={(e) => setOwner(e.target.value)}>
                {hqOptions.owners.map((name) => <option value={name} key={name}>{name}</option>)}
              </select>
            </div>
            <label className="page-head-sub" style={{display:"flex", alignItems:"center", gap:8}}>
              <input required type="checkbox" checked={internalOnly} onChange={(e) => setInternalOnly(e.target.checked)} />
              I authorize internal work only. Restricted actions require separate founder approval.
            </label>
            <p className="page-head-sub">{hqOptions.registration_mode === "agent" ? "This routes the request only. Receiving AI registers Jira and Tasks, and rechecks readiness using its own authorized access. Console records evidence, not independent verification." : "Jira and the matching Tasks row must be verified before any eligible current-sprint agent work."}</p>
          </>
        )}

        <div>
          <label className="field-label mono">ACCEPTANCE CRITERIA</label>
          <textarea
            className="textarea-ctrl"
            rows={3}
            placeholder="Describe expected behaviour and verification..."
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            required
          />
        </div>

        {err && <div className="pill pill-rose">{err}</div>}

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={saving || hqLoading || !hqOptions || (hqOptions.enabled && (!internalOnly || !owner || (placement !== "backlog" && !sprintId && !(hqOptions.registration_mode === "agent" && placement === "current"))))}>
            {saving ? "Saving request…" : hqOptions?.registration_mode === "agent" ? "Route for registration →" : hqOptions?.enabled ? "Register HQ task →" : "Queue for Agent Pickup →"}
          </button>
        </div>
      </form>
    </div>
  );
};

export const WorkspaceDrawer: React.FC<{
  open: boolean;
  ghStatus: GitHubStatus | null;
  onClose: () => void;
  onSynced: () => void;
}> = ({ open, ghStatus, onClose, onSynced }) => {
  const [repos, setRepos] = useState<{ full_name: string }[]>([]);
  const [selectedRepo, setSelectedRepo] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    if (!open || !ghStatus?.connected) return;
    apiGet<{ repos: { full_name: string }[] }>("/api/github/repos")
      .then((d) => {
        const list = d.repos || [];
        setRepos(list);
        if (list.length > 0 && !selectedRepo) setSelectedRepo(list[0].full_name);
      })
      .catch(() => setRepos([]));
  }, [open, ghStatus?.connected, selectedRepo]);

  if (!open) return null;

  const connectAndSync = async () => {
    if (!selectedRepo) return;
    setBusy(true);
    setMsg("");
    try {
      await apiPost("/api/github/connect-repo", { full_name: selectedRepo });
      setMsg(`Synced ${selectedRepo}`);
      onSynced();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Sync failed");
    } finally {
      setBusy(false);
    }
  };

  const syncAll = async () => {
    setBusy(true);
    setMsg("");
    try {
      await apiPost("/api/github/sync", {});
      setMsg("All connected repos synced.");
      onSynced();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Sync failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h3 style={{ margin: 0, fontSize: 17 }}>Workspace &amp; GitHub Sync</h3>
          <button type="button" className="btn" onClick={onClose}>
            <X size={14} />
          </button>
        </div>

        <div className="list-stack">
          <span className="field-label mono">CONNECT GITHUB REPO</span>
          {ghStatus?.install_url && (
            <a
              href={ghStatus.install_url}
              target="_blank"
              rel="noreferrer"
              className="btn"
              style={{ textDecoration: "none", justifyContent: "center" }}
            >
              Install / Configure GitHub App <ExternalLink size={13} />
            </a>
          )}
          {repos.length > 0 && (
            <select
              className="select-ctrl"
              value={selectedRepo}
              onChange={(e) => setSelectedRepo(e.target.value)}
            >
              {repos.map((r) => (
                <option key={r.full_name} value={r.full_name}>
                  {r.full_name}
                </option>
              ))}
            </select>
          )}
          <div style={{ display: "flex", gap: 8 }}>
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || !selectedRepo}
              onClick={connectAndSync}
              style={{ flex: 1, justifyContent: "center" }}
            >
              Connect &amp; Sync
            </button>
            <button type="button" className="btn" disabled={busy} onClick={syncAll}>
              <RefreshCw size={13} /> Sync All
            </button>
          </div>
          {msg && <span className="pill pill-green">{msg}</span>}
        </div>
      </div>
    </div>
  );
};

export const TokensModal: React.FC<{
  open: boolean;
  projects: ProjectInfo[];
  onClose: () => void;
}> = ({ open, projects, onClose }) => {
  const [tokens, setTokens] = useState<TokenItem[]>([]);
  const [repoId, setRepoId] = useState(projects[0]?.repo_id || "sendrin");
  const [newRaw, setNewRaw] = useState("");

  const load = () => {
    apiGet<{ tokens: TokenItem[] }>("/api/tokens")
      .then((d) => setTokens(d.tokens || []))
      .catch(() => setTokens([]));
  };

  useEffect(() => {
    if (open) load();
  }, [open]);

  if (!open) return null;

  const createToken = async () => {
    const res = await apiPost<{ raw_token?: string; token?: string }>("/api/tokens", {
      repo_id: repoId,
      developer_id: "owner",
    });
    setNewRaw(res.raw_token || res.token || "");
    load();
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h3 style={{ margin: 0, fontSize: 18 }}>Ingest Tokens</h3>
          <button type="button" className="btn" onClick={onClose}>
            <X size={14} />
          </button>
        </div>

        <div style={{ display: "flex", gap: 8 }}>
          <select
            className="select-ctrl"
            style={{ flex: 1 }}
            value={repoId}
            onChange={(e) => setRepoId(e.target.value)}
          >
            {projects.map((p) => (
              <option key={p.repo_id} value={p.repo_id}>
                {p.repo_id}
              </option>
            ))}
          </select>
          <button type="button" className="btn btn-primary" onClick={createToken}>
            + Generate Token
          </button>
        </div>

        {newRaw && (
          <div className="list-row" style={{ background: "var(--accent-bg)", borderColor: "var(--accent-brd)" }}>
            <span className="mono" style={{ fontSize: 11, wordBreak: "break-all" }}>
              {newRaw}
            </span>
          </div>
        )}

        <div className="list-stack" style={{ maxHeight: 240, overflowY: "auto" }}>
          {tokens.map((t) => (
            <div key={t.token_id} className="list-row">
              <div>
                <div className="mono" style={{ fontWeight: 600, fontSize: 12 }}>
                  {t.repo_id} · {t.token_id}
                </div>
                <div style={{ fontSize: 11, color: "var(--text-dim)" }}>
                  {t.revoked_at ? "Revoked" : "Active"}
                </div>
              </div>
              {!t.revoked_at && (
                <button
                  type="button"
                  className="btn"
                  onClick={async () => {
                    await apiPost(`/api/tokens/${t.token_id}/revoke`);
                    load();
                  }}
                >
                  Revoke
                </button>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};

interface InboxEventRow {
  event_id?: string;
  from_status?: string;
  to_status?: string;
  actor?: string;
  actor_role?: string;
  note?: string;
  created_at?: string;
}

export const InboxDrawer: React.FC<{
  item: InboxItem | null;
  onClose: () => void;
  onUpdated: (msg: string) => void;
}> = ({ item, onClose, onUpdated }) => {
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [history, setHistory] = useState<InboxEventRow[]>([]);

  useEffect(() => {
    if (!item) return;
    setReply("");
    setErr("");
    apiGet<{ events: InboxEventRow[] }>(`/api/inbox/${encodeURIComponent(item.inbox_id)}/events`)
      .then((d) => setHistory(d.events || []))
      .catch(() => setHistory([]));
  }, [item]);

  if (!item) return null;

  const sendReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reply.trim()) return;
    setBusy(true);
    setErr("");
    try {
      await apiPost(`/api/inbox/${encodeURIComponent(item.inbox_id)}/reply`, { note: reply.trim() });
      onUpdated("Reply sent to agent");
      onClose();
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Failed to send reply");
    } finally {
      setBusy(false);
    }
  };

  const requeueItem = async () => {
    setBusy(true);
    setErr("");
    try {
      const result = await apiPost<{item: InboxItem}>(`/api/inbox/${encodeURIComponent(item.inbox_id)}/requeue`, {}, item.hq_registration ? 120000 : 15000);
      onUpdated(result.item.status === "queued" ? "Requirement queued for agent pickup" : (result.item.status_note || "Requirement parked"));
      onClose();
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Failed to requeue");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <div>
            <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
              {item.repo_id} · {item.inbox_id} · {item.priority}
            </span>
            <h3 style={{ margin: "2px 0 0", fontSize: 17 }}>{item.title}</h3>
          </div>
          <button type="button" className="btn" onClick={onClose}>
            <X size={14} />
          </button>
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <span
            className={`pill mono ${
              item.status === "needs_info"
                ? "pill-amber"
                : item.status === "in_progress" || item.status === "queued"
                  ? "pill-green"
                  : item.status === "rejected"
                    ? "pill-rose"
                    : ""
            }`}
          >
            Status: {item.status}
          </span>
          {item.claimed_by && <span className="pill mono">Claimed: {item.claimed_by}</span>}
        </div>

        {item.hq_registration && (
          <div className="panel" style={{padding: 12}}>
            <div className="field-label mono">HQ REGISTRATION · {item.hq_registration.registration_status}</div>
            {item.hq_registration.registration_mode === "agent" && <p className="page-head-sub">Receiving-agent evidence only — not independently verified by Console. Local verification required before every job.</p>}
            <div className="list-row-sub">
              Jira: {item.hq_registration.jira_key || "not verified"} · Tasks: {item.hq_registration.task_id || "not verified"}
            </div>
            <div className="list-row-sub">Placement: {item.hq_registration.placement || "not set"} · Sprint: {item.hq_registration.sprint_id || "—"}</div>
            <div className="list-row-sub">HQ progress feedback: {item.hq_feedback_status || "not reported"}; human acceptance still required.</div>
            <span className={`pill mono ${item.hq_registration.dispatch_allowed ? "pill-green" : "pill-amber"}`}>
              {item.hq_registration.dispatch_allowed ? (item.hq_registration.registration_mode === "agent" ? "Agent reported ready; local recheck required" : "Eligible at last registration check") : "Dispatch blocked or parked"}
            </span>
          </div>
        )}
        {item.status_note && (
          <div
            className="panel"
            style={{
              background: item.status === "needs_info" ? "var(--am-bg)" : "var(--surface-2)",
              borderColor: item.status === "needs_info" ? "var(--am-brd)" : "var(--border)",
              padding: 12,
            }}
          >
            <div className="field-label mono" style={{ marginBottom: 4 }}>
              AGENT QUESTION / STATUS NOTE
            </div>
            <div style={{ fontSize: 13, lineHeight: 1.5, whiteSpace: "pre-wrap" }}>
              {item.status_note}
            </div>
          </div>
        )}

        <div>
          <div className="field-label mono">REQUIREMENT</div>
          <div
            style={{
              fontSize: 12.5,
              lineHeight: 1.5,
              color: "var(--text-muted)",
              whiteSpace: "pre-wrap",
              background: "var(--surface-2)",
              padding: 10,
              borderRadius: 8,
            }}
          >
            {item.requirement || item.description || "—"}
          </div>
        </div>

        <form onSubmit={sendReply} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <label className="field-label mono">CEO REPLY / CLARIFICATION</label>
          <textarea
            className="textarea-ctrl"
            rows={3}
            placeholder="Answer the agent's questions or provide updated instructions..."
            value={reply}
            onChange={(e) => setReply(e.target.value)}
          />
          {err && <div className="pill pill-rose">{err}</div>}
          <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
            <button type="button" className="btn" disabled={busy} onClick={requeueItem}>
              Requeue
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy || !reply.trim()}>
              {busy ? "Sending..." : "Send Reply →"}
            </button>
          </div>
        </form>

        <div>
          <div className="field-label mono">TIMELINE ({history.length})</div>
          <div className="list-stack" style={{ maxHeight: 220, overflowY: "auto" }}>
            {history.length === 0 ? (
              <div className="list-row" style={{ color: "var(--text-dim)" }}>
                No transition events yet.
              </div>
            ) : (
              history.map((ev, idx) => (
                <div key={ev.event_id || idx} className="list-row" style={{ alignItems: "flex-start" }}>
                  <div>
                    <div className="mono" style={{ fontSize: 11 }}>
                      {ev.from_status || "new"} → <strong>{ev.to_status}</strong> ({ev.actor || ev.actor_role || "system"})
                    </div>
                    {ev.note && (
                      <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
                        {ev.note}
                      </div>
                    )}
                  </div>
                  <span className="mono" style={{ fontSize: 10, color: "var(--text-dim)" }}>
                    {(ev.created_at || "").slice(11, 16)}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
