import React from "react";

// Small shared UI primitives. Kept together so the visual vocabulary
// (badges, pills, section headers) stays consistent across the dashboard.

export function VerificationBadge({ verification, withheldReason }) {
  // Drive the badge purely off the verification verdict the backend computed.
  const verdict = verification?.verdict;
  const map = {
    verified: { label: "Verified", cls: "bg-verified/10 text-verified ring-verified/20" },
    no_checkable_claims: { label: "Presented", cls: "bg-muted/10 text-muted ring-muted/20" },
    unsupported_claims: { label: "Withheld", cls: "bg-withheld/10 text-withheld ring-withheld/20" },
    contradicted: { label: "Withheld", cls: "bg-withheld/10 text-withheld ring-withheld/20" },
  };
  const fallback = withheldReason
    ? { label: "Withheld", cls: "bg-withheld/10 text-withheld ring-withheld/20" }
    : { label: "Presented", cls: "bg-muted/10 text-muted ring-muted/20" };
  const { label, cls } = map[verdict] || fallback;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ${cls}`}>
      <span className="h-1.5 w-1.5 rounded-full bg-current" />
      {label}
    </span>
  );
}

export function SourceBadge({ source }) {
  const isModel = source === "model";
  const cls = isModel
    ? "bg-model/10 text-model ring-model/20"
    : "bg-guardian/10 text-guardian ring-guardian/20";
  return (
    <span className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ${cls}`}>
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
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${tones[tone]}`}>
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
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-guardian" />
      {label}
    </span>
  );
}
