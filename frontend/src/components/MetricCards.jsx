import React from "react";

function Card({ label, value, sub, accent = "guardian", children }) {
  const bar = {
    guardian: "bg-guardian",
    model: "bg-model",
    amber: "bg-amber",
    verified: "bg-verified",
  }[accent];
  return (
    <div className="relative overflow-hidden rounded-xl border border-line bg-panel p-5 shadow-card">
      <span className={`absolute inset-y-0 left-0 w-1 ${bar}`} />
      <div className="font-mono text-[11px] uppercase tracking-[0.14em] text-muted">
        {label}
      </div>
      <div className="mt-2 flex items-baseline gap-2">
        <span className="nums font-display text-3xl font-bold text-ink">{value}</span>
        {sub && <span className="text-sm text-muted">{sub}</span>}
      </div>
      {children}
    </div>
  );
}

// Top-row metrics. Money and counts are the honest headline; the audit-chain
// pill is the trust headline.
export default function MetricCards({ summary, audit }) {
  const fmt = (n) => (n ?? 0).toLocaleString("en-IN");
  const total = summary?.records_processed ?? 0;
  const auto = summary?.auto_resolved ?? 0;
  const pct = total ? Math.round((auto / total) * 100) : 0;
  const queue = summary?.exception_queue ?? 0;
  const tput = summary?.throughput_per_sec
    ? Math.round(summary.throughput_per_sec).toLocaleString("en-IN")
    : "—";
  const chainValid = audit?.summary?.chain_valid;

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <Card label="Records reconciled" value={fmt(total)} sub="payments · settlements · bank" />
      <Card
        label="Auto-resolved"
        value={`${pct}%`}
        sub={`${fmt(auto)} records`}
        accent="verified"
      >
        <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-canvas">
          <div className="h-full rounded-full bg-verified" style={{ width: `${pct}%` }} />
        </div>
      </Card>
      <Card
        label="Exception queue"
        value={fmt(queue)}
        sub="sent to the agent"
        accent="amber"
      />
      <Card label="Throughput" value={tput} sub="records / sec" accent="model">
        <div className="mt-3">
          {chainValid == null ? (
            <span className="text-xs text-muted">audit chain: loading…</span>
          ) : chainValid ? (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-verified/10 px-2.5 py-1 text-xs font-semibold text-verified ring-1 ring-verified/20">
              <span className="h-1.5 w-1.5 rounded-full bg-verified" />
              Audit chain intact
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-withheld/10 px-2.5 py-1 text-xs font-semibold text-withheld ring-1 ring-withheld/20">
              <span className="h-1.5 w-1.5 rounded-full bg-withheld" />
              Chain broken
            </span>
          )}
        </div>
      </Card>
    </div>
  );
}
