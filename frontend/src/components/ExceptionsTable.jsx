import React, { useMemo, useState } from "react";
import { SectionTitle, Pill } from "./ui.jsx";
import {
  Search,
  Inbox,
  AlertTriangle,
  AlertOctagon,
  CircleDot,
} from "lucide-react";

const ANOMALY_ICON = {
  amount_mismatch: AlertTriangle,
  missing_settlement: AlertOctagon,
  duplicate_payment: CircleDot,
};

const anomalyTone = (a) =>
  a === "clean" ? "teal" : a === "amount_mismatch" ? "amber" : "red";

const resolutionTone = (r) => (r === "escalate" ? "red" : "amber");

function ConfidenceBar({ value }) {
  const pct = Math.round((value ?? 0) * 100);
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-canvas">
        <div
          className="h-full rounded-full bg-guardian transition-all duration-500"
          style={{ width: `${pct}%` }}
        />
      </div>
      <span className="nums text-xs text-muted">{pct}%</span>
    </div>
  );
}

// The 81-row exception queue. Filterable by anomaly, and every row is a click
// target that opens the detail drawer.
export default function ExceptionsTable({ rows, selectedId, onSelect }) {
  const [anomaly, setAnomaly] = useState("all");
  const [query, setQuery] = useState("");

  const anomalies = useMemo(() => {
    const set = new Set(rows.map((r) => r.anomaly));
    return ["all", ...Array.from(set).sort()];
  }, [rows]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return rows.filter((r) => {
      if (anomaly !== "all" && r.anomaly !== anomaly) return false;
      if (q && !`${r.record_id} ${r.matched_id || ""}`.toLowerCase().includes(q))
        return false;
      return true;
    });
  }, [rows, anomaly, query]);

  return (
    <div className="rounded-xl border border-line bg-panel shadow-card transition-shadow duration-200 hover:shadow-card-hover">
      <div className="border-b border-line p-5">
        <SectionTitle eyebrow="Human review" title="Exception queue">
          <span className="nums text-sm text-muted">
            {filtered.length} of {rows.length}
          </span>
        </SectionTitle>
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search record id…"
              className="w-56 rounded-lg border border-line bg-canvas pl-9 pr-3 py-1.5 text-sm text-ink placeholder:text-muted focus:border-guardian focus:outline-none focus:ring-2 focus:ring-guardian/20 transition-colors"
            />
          </div>
          <div className="flex flex-wrap gap-1.5">
            {anomalies.map((a) => (
              <button
                key={a}
                onClick={() => setAnomaly(a)}
                className={`rounded-full px-3 py-1 text-xs font-medium transition-all duration-150 ${
                  anomaly === a
                    ? "bg-ink text-white shadow-sm"
                    : "bg-canvas text-muted hover:bg-line/60 hover:text-ink"
                }`}
              >
                {a === "all" ? "All" : a.replace(/_/g, " ")}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="max-h-[560px] overflow-auto scroll-slim">
        <table className="w-full text-left text-sm">
          <thead className="sticky top-0 z-10 bg-panel shadow-[0_1px_0_0_theme(colors.line)]">
            <tr className="text-[11px] uppercase tracking-wide text-muted">
              <th className="px-5 py-3 font-medium">Record</th>
              <th className="px-3 py-3 font-medium">Type</th>
              <th className="px-3 py-3 font-medium">Anomaly</th>
              <th className="px-3 py-3 font-medium">Resolution</th>
              <th className="px-5 py-3 font-medium">Confidence</th>
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-5 py-16 text-center text-muted">
                  <div className="flex flex-col items-center gap-2">
                    <Inbox className="h-8 w-8 text-line" />
                    <span className="text-sm">No records match this filter.</span>
                  </div>
                </td>
              </tr>
            ) : (
              filtered.map((r, idx) => {
                const active = r.record_id === selectedId;
                const AIcon = ANOMALY_ICON[r.anomaly];
                return (
                  <tr
                    key={r.record_id}
                    onClick={() => onSelect(r.record_id)}
                    className={`cursor-pointer border-b border-line/50 transition-colors duration-150 ${
                      active
                        ? "bg-guardian/[0.06]"
                        : `${idx % 2 === 1 ? "bg-canvas/40" : ""} hover:bg-canvas`
                    }`}
                  >
                    <td className="px-5 py-3">
                      <span className="font-mono text-xs text-ink">{r.record_id}</span>
                    </td>
                    <td className="px-3 py-3 text-muted">{r.record_type}</td>
                    <td className="px-3 py-3">
                      <span className="inline-flex items-center gap-1.5">
                        {AIcon && (
                          <AIcon
                            className={`h-3 w-3 ${
                              anomalyTone(r.anomaly) === "amber"
                                ? "text-amber"
                                : "text-withheld"
                            }`}
                          />
                        )}
                        <Pill tone={anomalyTone(r.anomaly)}>
                          {r.anomaly.replace(/_/g, " ")}
                        </Pill>
                      </span>
                      <Pill tone={anomalyTone(r.anomaly)}>
                        {r.anomaly.replace(/_/g, " ")}
                      </Pill>
                    </td>
                    <td className="px-3 py-3">
                      <Pill tone={resolutionTone(r.resolution)}>
                        {r.resolution}
                      </Pill>
                    </td>
                    <td className="px-5 py-3">
                      <ConfidenceBar value={r.confidence} />
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
