import React from "react";
import { SectionTitle, Pill } from "./ui.jsx";

const shortHash = (h) => (h ? `${h.slice(0, 10)}…${h.slice(-6)}` : "—");

// The tamper-evident story: a SHA-256 hash chain over every agent action.
// The chain-valid banner is the headline; the event list is the receipts.
export default function AuditTrail({ audit }) {
  if (!audit) {
    return (
      <div className="rounded-xl border border-line bg-panel p-8 text-center text-sm text-muted shadow-card">
        Loading audit trail…
      </div>
    );
  }

  const { summary, events = [] } = audit;
  const valid = summary?.chain_valid;
  const actions = summary?.actions || {};

  return (
    <div className="space-y-4">
      <div
        className={`rounded-xl border p-5 shadow-card ${
          valid
            ? "border-verified/25 bg-verified/[0.05]"
            : "border-withheld/25 bg-withheld/[0.05]"
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="font-mono text-[11px] uppercase tracking-[0.16em] text-muted">
              Tamper-evident log
            </div>
            <div
              className={`mt-1 font-display text-xl font-bold ${
                valid ? "text-verified" : "text-withheld"
              }`}
            >
              {valid ? "Hash chain intact" : "Hash chain broken"}
            </div>
            {summary?.chain_error && (
              <p className="mt-1 text-xs text-withheld">{summary.chain_error}</p>
            )}
          </div>
          <div className="text-right text-xs text-muted">
            <div className="nums">{summary?.events ?? events.length} events</div>
            <div className="font-mono">head {shortHash(summary?.head_hash)}</div>
          </div>
        </div>
        {Object.keys(actions).length > 0 && (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {Object.entries(actions).map(([a, n]) => (
              <Pill key={a} tone="neutral">
                {a} · {n}
              </Pill>
            ))}
          </div>
        )}
      </div>

      <div className="rounded-xl border border-line bg-panel shadow-card">
        <div className="border-b border-line p-5">
          <SectionTitle eyebrow="Chronology" title="Recent events" />
        </div>
        <div className="max-h-[420px] overflow-auto">
          {events.length === 0 ? (
            <p className="p-8 text-center text-sm text-muted">No events recorded yet.</p>
          ) : (
            <ul className="divide-y divide-line/70">
              {events
                .slice()
                .reverse()
                .map((e) => (
                  <li key={e.seq} className="flex items-center gap-3 px-5 py-2.5 text-sm">
                    <span className="nums w-8 shrink-0 font-mono text-xs text-muted">
                      #{e.seq}
                    </span>
                    <span className="w-24 shrink-0 font-medium text-guardian">{e.action}</span>
                    <span className="flex-1 truncate font-mono text-xs text-ink">
                      {e.target || "—"}
                    </span>
                    <span className="hidden shrink-0 font-mono text-[10px] text-muted sm:inline">
                      {shortHash(e.hash)}
                    </span>
                  </li>
                ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
