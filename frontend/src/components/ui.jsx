import React from "react";
import {
  CheckCircle2,
  ShieldAlert,
  Eye,
  Cpu,
  Sparkles,
  Loader2,
} from "lucide-react";

// Small shared UI primitives. Kept together so the visual vocabulary
// (badges, pills, section headers) stays consistent across the dashboard.

export function VerificationBadge({ verification, withheldReason }) {
  // Drive the badge purely off the verification verdict the backend computed.
  const verdict = verification?.verdict;
  const map = {
    verified: {
      label: "Verified",
      cls: "bg-verified/10 text-verified ring-verified/20",
      Icon: CheckCircle2,
    },
    no_checkable_claims: {
      label: "Presented",
      cls: "bg-muted/10 text-muted ring-muted/20",
      Icon: Eye,
    },
    unsupported_claims: {
      label: "Withheld",
      cls: "bg-withheld/10 text-withheld ring-withheld/20",
      Icon: ShieldAlert,
    },
    contradicted: {
      label: "Withheld",
      cls: "bg-withheld/10 text-withheld ring-withheld/20",
      Icon: ShieldAlert,
    },
  };
  const fallback = withheldReason
    ? {
        label: "Withheld",
        cls: "bg-withheld/10 text-withheld ring-withheld/20",
        Icon: ShieldAlert,
      }
    : { label: "Presented", cls: "bg-muted/10 text-muted ring-muted/20", Icon: Eye };
  const { label, cls, Icon } = map[verdict] || fallback;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ${cls}`}
    >
      <Icon className="h-3 w-3" />
      {label}
    </span>
  );
}

export function SourceBadge({ source }) {
  const isModel = source === "model";
  const cls = isModel
    ? "bg-model/10 text-model ring-model/20"
    : "bg-guardian/10 text-guardian ring-guardian/20";
  const Icon = isModel ? Sparkles : Cpu;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ${cls}`}
    >
      <Icon className="h-3 w-3" />
      {isModel ? "AI finding" : "Deterministic"}
    </span>
  );
}

export function Pill({ children, tone = "neutral" }) {
  const tones = {
    neutral: "bg-canvas text-muted ring-line",
    teal: "bg-guardian/10 text-guardian ring-guardian/20",
    amber: "bg-amber/10 text-amber ring-amber/20",
    red: "bg-withheld/10 text-withheld ring-withheld/20",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

export function SectionTitle({ eyebrow, title, children }) {
  return (
    <div className="mb-4 flex items-end justify-between gap-4">
      <div>
        {eyebrow && (
          <div className="mb-1 font-mono text-[11px] uppercase tracking-[0.18em] text-guardian">
            {eyebrow}
          </div>
        )}
        <h2 className="font-display text-lg font-semibold text-ink">{title}</h2>
      </div>
      {children}
    </div>
  );
}

export function Spinner({ label }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-muted">
      <Loader2 className="h-4 w-4 animate-spin text-guardian" />
      {label}
    </span>
  );
}
