import React from "react";
import { SectionTitle, Pill } from "./ui.jsx";
import {
  ShieldCheck,
  ShieldAlert,
  Search,
  FileText,
  CheckCircle2,
  AlertTriangle,
  Wrench,
  ArrowRight,
  Inbox,
} from "lucide-react";

const shortHash = (h) => (h ? `${h.slice(0, 10)}…${h.slice(-6)}` : "—");

const ACTION_ICONS = {
  investigate: Search,
  investigate_with_model: Search,
  verify: CheckCircle2,
  escalate: AlertTriangle,
  tool_call: Wrench,
  resolve: CheckCircle2,
};

function ActionIcon({ action }) {
  // Match the first action keyword found
  const key = Object.keys(ACTION_ICONS).find((k) =>
    action?.toLowerCase().includes(k)
  );
  const Icon = key ? ACTION_ICONS[key] : ArrowRight;
  return <Icon className="h-3.5 w-3.5 shrink-0 text-guardian/70" />;
}

// The tamper-evident story: a SHA-256 hash chain over every agent action.
// The chain-valid banner is the headline; the event list is the receipts.
export default function AuditTrail({ audit }) {
  if (!audit) {
    return (
      <div className="rounded-xl border border-line bg-panel p-8 shadow-card">
        <div className="flex flex-col items-center gap-3">
          <div className="skeleton h-6 w-40 rounded" />
          <div className="skeleton h-4 w-56 rounded" />
          <div className="mt-4 space-y-2">
            {Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="skeleton h-10 w-full rounded-lg" style={{ width: `${Math.max(300, 600 - i * 30)}px` }} />
            ))}
          </div>
        </div>
      </div>
    );
  }

  const { summary, events = [] } = audit;
  const valid = summary?.chain_valid;
  const actions = summary?.actions || {};

  return (
    <div className="space-y-4 animate-fade-in">
      <div
        className={`rounded-xl border p-5 shadow-card transition-shadow duration-200 hover:shadow-card-hover ${
          valid
            ? "border-verified/25 bg-verified/[0.05]"
            : "border-withheld/25 bg-withheld/[0.05]"
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-3">
            <div
              className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg ${
                valid ? "bg-verified/10 text-verified" : "bg-withheld/10 text-withheld"
              }`}
            >
              {valid ? (
                <ShieldCheck className="h-5 w-5" />
              ) : (
                <ShieldAlert className="h-5 w-5" />
              )}
            </div>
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

      <div className="rounded-xl border border-line bg-panel shadow-card transition-shadow duration-200 hover:shadow-card-hover">
        <div className="border-b border-line p-5">
          <SectionTitle eyebrow="Chronology" title="Recent events" />
        </div>
        <div className="max-h-[420px] overflow-auto scroll-slim">
          {events.length === 0 ? (
            <div className="flex flex-col items-center gap-2 p-8 text-muted">
              <Inbox className="h-8 w-8 text-line" />
              <p className="text-sm">No events recorded yet.</p>
            </div>
          ) : (
            <ul className="divide-y divide-line/50">
              {events
                .slice()
                .reverse()
                .map((e) => (
                  <li
                    key={e.seq}
                    className="group flex items-center gap-3 px-5 py-3 text-sm transition-colors duration-150 hover:bg-canvas/70"
                  >
                    <span className="nums w-8 shrink-0 font-mono text-xs text-muted">
                      #{e.seq}
                    </span>
                    <ActionIcon action={e.action} />
                    <span
                      className="w-48 shrink-0 truncate font-medium text-guardian"
                      title={e.action}
                    >
                      {e.action}
                    </span>
                    <span className="flex-1 truncate font-mono text-xs text-ink">
                      {e.target || "—"}
                    </span>
                    <span className="hidden shrink-0 rounded bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-muted transition-colors group-hover:bg-line/60 sm:inline">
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