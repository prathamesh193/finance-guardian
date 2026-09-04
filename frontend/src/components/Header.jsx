import React from "react";
import { Shield, Wifi, WifiOff } from "lucide-react";

// The header is the page's thesis: the engine does the accounting, the AI only
// investigates what the engine deliberately refused to auto-resolve.
export default function Header({ health }) {
  const online = health?.status === "ok";
  return (
    <header className="relative overflow-hidden border-b border-line bg-panel">
      <div className="ledger-grid pointer-events-none absolute inset-0 opacity-70" />
      <div className="relative mx-auto max-w-[1400px] px-6 py-5 sm:px-8">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3.5">
            <div className="relative flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-guardian to-ink font-display text-sm font-bold tracking-tight text-white shadow-card">
              <Shield className="h-5 w-5" />
            </div>
            <div>
              <h1 className="font-display text-xl font-bold tracking-tight text-ink">
                Finance Guardian
              </h1>
              <p className="text-[13px] text-muted">
                Deterministic reconciliation · AI investigates the tail
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2.5 rounded-full border border-line bg-canvas px-3.5 py-1.5 transition-colors">
            <span className="relative flex items-center">
              <span
                className={`h-2 w-2 rounded-full ${
                  online ? "bg-verified" : "bg-withheld"
                }`}
              />
              {online && (
                <span className="absolute inset-0 h-2 w-2 animate-pulse-dot rounded-full bg-verified" />
              )}
            </span>
            {online ? (
              <Wifi className="h-3.5 w-3.5 text-verified" />
            ) : (
              <WifiOff className="h-3.5 w-3.5 text-withheld" />
            )}
            <span className="font-mono text-xs text-muted">
              {online ? "API online" : "API unreachable"}
            </span>
          </div>
        </div>
      </div>
    </header>
  );
}
