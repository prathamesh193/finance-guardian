import React, { useEffect, useRef, useState } from "react";
import {
  Database,
  CheckCircle2,
  AlertTriangle,
  Zap,
  ShieldCheck,
  ShieldAlert,
} from "lucide-react";

// ── Animated count-up hook ────────────────────────────────────────
// Purely presentational — animates from 0 to `target` over `duration`ms.
// Timer is cleaned up in the useEffect return so it never leaks on
// re-renders or when MetricCards refreshes on a data poll.
function useCountUp(target, duration = 900) {
  const [value, setValue] = useState(0);
  const prevTarget = useRef(target);

  useEffect(() => {
    // Parse target: handles "1,200", "95%", "—", etc.
    const num =
      typeof target === "string"
        ? parseFloat(target.replace(/[^0-9.-]/g, ""))
        : target;
    if (!Number.isFinite(num) || num === 0) {
      setValue(target);
      return;
    }

    const start = typeof prevTarget.current === "number" ? 0 : 0;
    const startTime = performance.now();
    let rafId;

    const tick = (now) => {
      const elapsed = now - startTime;
      const progress = Math.min(elapsed / duration, 1);
      // Ease-out cubic
      const eased = 1 - Math.pow(1 - progress, 3);
      const current = Math.round(start + (num - start) * eased);

      // Format to match original style (en-IN locale)
      if (typeof target === "string" && target.includes("%")) {
        setValue(`${current}%`);
      } else {
        setValue(current.toLocaleString("en-IN"));
      }

      if (progress < 1) {
        rafId = requestAnimationFrame(tick);
      }
    };

    rafId = requestAnimationFrame(tick);
    prevTarget.current = target;

    return () => {
      cancelAnimationFrame(rafId);
    };
  }, [target, duration]);

  return value;
}

const CARD_ICONS = {
  guardian: Database,
  verified: CheckCircle2,
  amber: AlertTriangle,
  model: Zap,
};

function Card({ label, value, sub, accent = "guardian", children }) {
  const bar = {
    guardian: "bg-guardian",
    model: "bg-model",
    amber: "bg-amber",
    verified: "bg-verified",
  }[accent];

  const iconBg = {
    guardian: "bg-guardian/10 text-guardian",
    model: "bg-model/10 text-model",
    amber: "bg-amber/10 text-amber",
    verified: "bg-verified/10 text-verified",
  }[accent];

  const Icon = CARD_ICONS[accent];
  const animatedValue = useCountUp(value);

  return (
    <div className="group relative overflow-hidden rounded-xl border border-line bg-panel p-5 shadow-card transition-all duration-200 hover:-translate-y-0.5 hover:shadow-card-hover">
      <span className={`absolute inset-y-0 left-0 w-1 ${bar}`} />
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="font-mono text-[11px] uppercase tracking-[0.14em] text-muted">
            {label}
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="nums font-display text-3xl font-bold text-ink">
              {animatedValue}
            </span>
            {sub && <span className="text-sm text-muted">{sub}</span>}
          </div>
        </div>
        {Icon && (
          <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${iconBg}`}>
            <Icon className="h-[18px] w-[18px]" />
          </div>
        )}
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
          <div
            className="h-full rounded-full bg-gradient-to-r from-verified to-verified/70 transition-all duration-700"
            style={{ width: `${pct}%` }}
          />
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
            <div className="flex items-center gap-2">
              <div className="skeleton h-6 w-28 rounded-full" />
            </div>
          ) : chainValid ? (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-verified/10 px-2.5 py-1 text-xs font-semibold text-verified ring-1 ring-verified/20">
              <ShieldCheck className="h-3.5 w-3.5" />
              Audit chain intact
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-withheld/10 px-2.5 py-1 text-xs font-semibold text-withheld ring-1 ring-withheld/20">
              <ShieldAlert className="h-3.5 w-3.5" />
              Chain broken
            </span>
          )}
        </div>
      </Card>
    </div>
  );
}
