import React, { useState } from "react";
import { VerificationBadge, SourceBadge, Pill } from "./ui.jsx";

function ToolCall({ call }) {
  const [open, setOpen] = useState(false);
  const byModel = call.requested_by === "model";
  return (
    <div className="rounded-lg border border-line bg-canvas/60">
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left"
      >
        <span className="flex items-center gap-2">
          <span className="font-mono text-xs font-semibold text-ink">{call.tool}</span>
          <Pill tone={byModel ? "amber" : "neutral"}>
            {byModel ? "model asked" : "planned"}
          </Pill>
        </span>
        <span className="text-xs text-muted">{open ? "hide" : "details"}</span>
      </button>
      {call.why && <p className="px-3 pb-1 text-xs text-muted">{call.why}</p>}
      {open && (
        <div className="space-y-2 px-3 pb-3">
          <Field label="args" value={call.args} />
          <Field label="result" value={call.result} />
        </div>
      )}
    </div>
  );
}

function Field({ label, value }) {
  const text =
    typeof value === "string" ? value : JSON.stringify(value, null, 2);
  return (
    <div>
      <div className="mb-1 font-mono text-[10px] uppercase tracking-wide text-muted">
        {label}
      </div>
      <pre className="max-h-40 overflow-auto rounded-md bg-ink/[0.04] p-2 font-mono text-[11px] leading-relaxed text-ink">
        {text}
      </pre>
    </div>
  );
}

function Finding({ inv }) {
  return (
    <div className="rounded-lg border border-line bg-panel p-4">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <SourceBadge source={inv.finding_source} />
        <VerificationBadge verification={inv.verification} withheldReason={inv.withheld_reason} />
        {inv.used_llm && (
          <Pill tone="neutral">
            {inv.model} · {inv.steps_used} step{inv.steps_used === 1 ? "" : "s"}
          </Pill>
        )}
      </div>
      <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink">
        {inv.presented_finding || "No finding available."}
      </p>
      {inv.withheld_reason && (
        <p className="mt-2 rounded-md bg-withheld/[0.06] px-3 py-2 text-xs text-withheld">
          The model's own wording was withheld: {inv.withheld_reason}
        </p>
      )}
      {inv.verification && inv.verification.contradicted?.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs text-withheld">
          {inv.verification.contradicted.map((c, i) => (
            <li key={i}>✗ {c.text} — {c.detail}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default Finding;
export { ToolCall, Field };
