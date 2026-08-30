import React from "react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell as PieCell,
  LabelList,
} from "recharts";
import { SectionTitle } from "./ui.jsx";

const humanize = (k) =>
  k.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

function Panel({ children, className = "" }) {
  return (
    <div className={`rounded-xl border border-line bg-panel p-5 shadow-card ${className}`}>
      {children}
    </div>
  );
}

function ChartTip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-line bg-panel px-3 py-2 text-xs shadow-card">
      <div className="font-medium text-ink">{label ?? payload[0].name}</div>
      <div className="nums text-muted">{payload[0].value.toLocaleString("en-IN")} records</div>
    </div>
  );
}

// by_anomaly, with "clean" dropped — clean records aren't the story here, the
// distribution of *problems* is.
export function AnomalyChart({ summary }) {
  const raw = summary?.by_anomaly || {};
  const data = Object.entries(raw)
    .filter(([k]) => k !== "clean")
    .map(([name, value]) => ({ name: humanize(name), value }))
    .sort((a, b) => b.value - a.value);

  return (
    <Panel>
      <SectionTitle eyebrow="Distribution" title="Anomalies by type" />
      {data.length === 0 ? (
        <p className="py-10 text-center text-sm text-muted">No anomalies detected.</p>
      ) : (
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} layout="vertical" margin={{ left: 8, right: 24 }}>
              <XAxis type="number" hide />
              <YAxis
                type="category"
                dataKey="name"
                width={130}
                tick={{ fontSize: 12, fill: "#5B6B7B" }}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip cursor={{ fill: "rgba(14,124,107,0.06)" }} content={<ChartTip />} />
              <Bar dataKey="value" fill="#0E7C6B" radius={[0, 6, 6, 0]} barSize={18}>
                <LabelList
                  dataKey="value"
                  position="right"
                  className="nums"
                  style={{ fontSize: 12, fill: "#0D1B2A" }}
                />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </Panel>
  );
}

const RES_COLORS = {
  auto_match: "#0E7C6B",
  exception: "#B45309",
  escalate: "#B91C1C",
};

// by_resolution as a donut: the overwhelming green slice is the point.
export function ResolutionChart({ summary }) {
  const raw = summary?.by_resolution || {};
  const data = Object.entries(raw).map(([name, value]) => ({
    key: name,
    name: humanize(name),
    value,
  }));
  const total = data.reduce((s, d) => s + d.value, 0);

  return (
    <Panel>
      <SectionTitle eyebrow="Outcome" title="Resolution mix" />
      {total === 0 ? (
        <p className="py-10 text-center text-sm text-muted">Nothing reconciled yet.</p>
      ) : (
        <div className="flex items-center gap-4">
          <div className="relative h-56 w-56 shrink-0">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={data}
                  dataKey="value"
                  nameKey="name"
                  innerRadius={62}
                  outerRadius={92}
                  paddingAngle={2}
                  stroke="none"
                >
                  {data.map((d) => (
                    <PieCell key={d.key} fill={RES_COLORS[d.key] || "#94A3B8"} />
                  ))}
                </Pie>
                <Tooltip content={<ChartTip />} />
              </PieChart>
            </ResponsiveContainer>
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
              <span className="nums font-display text-2xl font-bold text-ink">
                {total.toLocaleString("en-IN")}
              </span>
              <span className="text-[11px] uppercase tracking-wide text-muted">records</span>
            </div>
          </div>
          <ul className="flex-1 space-y-2">
            {data.map((d) => (
              <li key={d.key} className="flex items-center justify-between text-sm">
                <span className="flex items-center gap-2 text-ink">
                  <span
                    className="h-2.5 w-2.5 rounded-sm"
                    style={{ background: RES_COLORS[d.key] || "#94A3B8" }}
                  />
                  {d.name}
                </span>
                <span className="nums text-muted">
                  {d.value.toLocaleString("en-IN")}
                  <span className="ml-1 text-xs">
                    ({total ? Math.round((d.value / total) * 100) : 0}%)
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Panel>
  );
}
