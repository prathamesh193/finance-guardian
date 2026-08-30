import React, { useMemo, useState } from "react";
import { SectionTitle, Pill } from "./ui.jsx";

const anomalyTone = (a) =>
  a === "clean" ? "teal" : a === "amount_mismatch" ? "amber" : "red";

const resolutionTone = (r) => (r === "escalate" ? "red" : "amber");

function ConfidenceBar({ value }) {
  const pct = Math.round((value ?? 0) * 100);
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-canvas">
        <div className="h-full rounded-full bg-guardian" style={{ width: `${pct}%` }} />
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
      if (q && !`${r.record_id} ${r.matched_id || ""}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [rows, anomaly, query]);

  return (
    <div className="rounded-xl border border-line bg-panel shadow-card">
      <div className="border-b border-line p-5">
        <SectionTitle eyebrow="Human review" title="Exception queue">
          <span className="nums text-sm text-muted">
            {filtered.length} of {rows.length}
          </span>
        </SectionTitle>
        <div className="flex flex-wrap items-center gap-2">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search record id…"
            className="w-56 rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink placeholder:text-muted focus:border-guardian focus:outline-none focus:ring-2 focus:ring-guardian/20"
          />
          <div className="flex flex-wrap gap-1.5">
            {anomalies.map((a) => (
              <button
                key={a}
                onClick={() => setAnomaly(a)}
                className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                  anomaly === a
                    ? "bg-ink text-white"
                    : "bg-canvas text-muted hover:bg-line/60"
                }`}
              >
                {a === "all" ? "All" : a.replace(/_/g, " ")}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="max-h-[560px] overflow-auto">
        <table className="w-full text-left text-sm">
          <thead className="sticky top-0 z-10 bg-panel">
            <tr className="border-b border-line text-[11px] uppercase tracking-wide text-muted">
              <th className="px-5 py-2.5 font-medium">Record</th>
              <th className="px-3 py-2.5 font-medium">Type</th>
              <th className="px-3 py-2.5 font-medium">Anomaly</th>
              <th className="px-3 py-2.5 font-medium">Resolution</th>
              <th className="px-5 py-2.5 font-medium">Confidence</th>
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-5 py-12 text-center text-muted">
                  No records match this filter.
                </td>
              </tr>
            ) : (
              filtered.map((r) => {
                const active = r.record_id === selectedId;
                return (
                  <tr
                    key={r.record_id}
                    onClick={() => onSelect(r.record_id)}
                    className={`cursor-pointer border-b border-line/70 transition ${
                      active ? "bg-guardian/[0.06]" : "hover:bg-canvas"
                    }`}
                  >
                    <td className="px-5 py-3">
                      <span className="font-mono text-xs text-ink">{r.record_id}</span>
                    </td>
                    <td className="px-3 py-3 text-muted">{r.record_type}</td>
                    <td className="px-3 py-3">
                      <Pill tone={anomalyTone(r.anomaly)}>{r.anomaly.replace(/_/g, " ")}</Pill>
                    </td>
                    <td className="px-3 py-3">
                      <Pill tone={resolutionTone(r.resolution)}>{r.resolution}</Pill>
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
