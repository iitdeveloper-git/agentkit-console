import React from "react";
import {
  BookOpen,
  Bot,
  BrainCircuit,
  Briefcase,
  ClipboardList,
  Compass,
  Cpu,
  FlaskConical,
  Hammer,
  Layers,
  Megaphone,
  Palette,
  Rocket,
  SearchCheck,
  Server,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  UserCheck,
} from "lucide-react";

interface RoleVisual {
  label: string;
  short: string;
  bg: string;
  fg: string;
  brd: string;
  Icon: React.ComponentType<{ size?: number; strokeWidth?: number }>;
}

const ROLE_MAP: Record<string, RoleVisual> = {
  builder: {
    label: "Builder",
    short: "BL",
    bg: "var(--accent-bg)",
    fg: "var(--accent)",
    brd: "var(--accent-brd)",
    Icon: Hammer,
  },
  reviewer: {
    label: "Reviewer",
    short: "RV",
    bg: "var(--accent-bg)",
    fg: "var(--accent)",
    brd: "var(--accent-brd)",
    Icon: SearchCheck,
  },
  manager: {
    label: "Eng Manager",
    short: "EM",
    bg: "var(--sec-bg)",
    fg: "var(--secondary)",
    brd: "var(--sec-brd)",
    Icon: ClipboardList,
  },
  "eng-manager": {
    label: "Eng Manager",
    short: "EM",
    bg: "var(--sec-bg)",
    fg: "var(--secondary)",
    brd: "var(--sec-brd)",
    Icon: ClipboardList,
  },
  cto: {
    label: "CTO",
    short: "CT",
    bg: "var(--am-bg)",
    fg: "var(--amber)",
    brd: "var(--am-brd)",
    Icon: Compass,
  },
  architect: {
    label: "Architect",
    short: "AR",
    bg: "var(--sec-bg)",
    fg: "var(--secondary)",
    brd: "var(--sec-brd)",
    Icon: Layers,
  },
  tester: {
    label: "Tester",
    short: "TS",
    bg: "var(--accent-bg)",
    fg: "var(--accent)",
    brd: "var(--accent-brd)",
    Icon: FlaskConical,
  },
  verifier: {
    label: "Verifier",
    short: "VR",
    bg: "var(--accent-bg)",
    fg: "var(--accent)",
    brd: "var(--accent-brd)",
    Icon: Rocket,
  },
  security: {
    label: "Security",
    short: "SC",
    bg: "var(--ro-bg)",
    fg: "var(--rose)",
    brd: "var(--ro-brd)",
    Icon: ShieldCheck,
  },
  deployer: {
    label: "Deployer",
    short: "DP",
    bg: "var(--sec-bg)",
    fg: "var(--secondary)",
    brd: "var(--sec-brd)",
    Icon: Server,
  },
  "product-manager": {
    label: "Product Manager",
    short: "PM",
    bg: "var(--am-bg)",
    fg: "var(--amber)",
    brd: "var(--am-brd)",
    Icon: Briefcase,
  },
  owner: {
    label: "Owner (CEO)",
    short: "CEO",
    bg: "var(--am-bg)",
    fg: "var(--amber)",
    brd: "var(--am-brd)",
    Icon: UserCheck,
  },
  "market-analyst": {
    label: "Market Analyst",
    short: "MA",
    bg: "var(--info-bg)",
    fg: "var(--info)",
    brd: "var(--info-brd)",
    Icon: TrendingUp,
  },
  "sales-marketing": {
    label: "Sales & Marketing",
    short: "SM",
    bg: "var(--sec-bg)",
    fg: "var(--secondary)",
    brd: "var(--sec-brd)",
    Icon: Megaphone,
  },
  "ui-ux": {
    label: "UI/UX",
    short: "UX",
    bg: "var(--am-bg)",
    fg: "var(--amber)",
    brd: "var(--am-brd)",
    Icon: Palette,
  },
  "ui-ux-designer": {
    label: "UI/UX",
    short: "UX",
    bg: "var(--am-bg)",
    fg: "var(--amber)",
    brd: "var(--am-brd)",
    Icon: Palette,
  },
  docs: {
    label: "Docs",
    short: "DC",
    bg: "var(--surface-2)",
    fg: "var(--text-muted)",
    brd: "var(--border)",
    Icon: BookOpen,
  },
};

export function formatRoleName(role: string): string {
  const key = (role || "builder").toLowerCase();
  if (ROLE_MAP[key]) return ROLE_MAP[key].label;
  return key
    .split(/[-_]/)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}

export const RoleAvatar: React.FC<{
  role: string;
  size?: "sm" | "md";
  status?: string;
}> = ({ role, size = "md", status }) => {
  const key = (role || "builder").toLowerCase();
  const cfg = ROLE_MAP[key] || {
    label: formatRoleName(role),
    short: key.slice(0, 2).toUpperCase(),
    bg: "var(--surface-2)",
    fg: "var(--text-muted)",
    brd: "var(--border)",
    Icon: Bot,
  };
  const Icon = cfg.Icon;
  const isBlocked = status === "blocked";
  const isWaiting = status === "waiting";
  const bg = isBlocked ? "var(--ro-bg)" : isWaiting ? "var(--am-bg)" : cfg.bg;
  const fg = isBlocked ? "var(--rose)" : isWaiting ? "var(--amber)" : cfg.fg;
  const brd = isBlocked ? "var(--ro-brd)" : isWaiting ? "var(--am-brd)" : cfg.brd;

  const px = size === "sm" ? 26 : 34;
  const dotCls =
    status === "working" || status === "waiting" || status === "blocked"
      ? status
      : "";
  return (
    <span className={`role-avatar-wrap ${status || ""}`}>
      <span
        className="role-avatar"
        title={cfg.label}
        style={{
          width: px,
          height: px,
          background: bg,
          color: fg,
          borderColor: brd,
        }}
      >
        <Icon size={size === "sm" ? 13 : 16} strokeWidth={2} />
      </span>
      {dotCls && <span className={`role-status-dot ${dotCls}`} />}
    </span>
  );
};

export const ModelBadge: React.FC<{ model: string }> = ({ model }) => {
  const m = (model || "unrecorded").toLowerCase();
  let Icon: React.ComponentType<{ size?: number; strokeWidth?: number }> = Cpu;
  let cls = "model-pill";
  if (m.includes("claude") || m.includes("opus") || m.includes("sonnet")) {
    Icon = BrainCircuit;
    cls += " model-claude";
  } else if (m.includes("gemini")) {
    Icon = Sparkles;
    cls += " model-gemini";
  } else if (m.includes("gpt") || m.includes("o1") || m.includes("o3")) {
    Icon = Bot;
    cls += " model-gpt";
  }
  return (
    <span className={cls} title={`Model: ${model}`}>
      <Icon size={12} strokeWidth={2} />
      <span>{model || "unrecorded"}</span>
    </span>
  );
};
