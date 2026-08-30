import React from "react";

// The header is the page's thesis: the engine does the accounting, the AI only
// investigates what the engine deliberately refused to auto-resolve.
export default function Header({ health }) {
  const online = health?.status === "ok";
  return (
    <header className="relative overflow-hidden border-b border-line bg-panel">
      <div className="ledger-grid pointer-events-none absolute inset-0 opacity-70" />
      <div className="relative mx-auto max-w-[1400px] px-6 py-7 sm:px-8">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-ink font-display text-lg font-bold text-white shadow-card">
              FG
            </div>
            <div>
              <h1 className="font-display text-xl font-bold tracking-tight text-ink">
                Finance Guardian
              </h1>
              <p className="text-sm text-muted">
                Deterministic reconciliation. The AI only investigates the tail.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 rounded-full border border-line bg-canvas px-3 py-1.5">
            <span
              className={`h-2 w-2 rounded-full ${
                online ? "bg-verified" : "bg-withheld"
              }`}
            />
            <span className="font-mono text-xs text-muted">
              {online ? "API online" : "API unreachable"}
            </span>
          </div>
        </div>
      </div>
    </header>
  );
}
