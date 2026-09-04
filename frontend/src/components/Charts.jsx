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
import { BarChart3, PieChart as PieIcon, Inbox } from "lucide-react";

const humanize = (k) =>
  k.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

function Panel({ children, className = "" }) {
  return (
    <div
      className={`rounded-xl border border-line bg-panel p-5 shadow-card transition-shadow duration-200 hover:shadow-card-hover ${className}`}
    >
      {children}
    </div>
  );
}

function ChartTip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-line bg-panel px-3 py-2 text-xs shadow-card-hover">
      <div className="font-medium text-ink">{label ?? payload[0].name}</div>
      <div className="nums text-muted">
        {payload[0].value.toLocaleString("en-IN")} records
      </div>
    </div>
  );
}

const truncateLabel = (s, max = 18) =>
  s.length > max ? `${s.slice(0, max - 1).trimEnd()}…` : s;

// Custom Y-axis tick: renders the category name on a single line, truncated
// with an ellipsis if it's too long for the axis width, with the full name
// available as a native tooltip on hover. This keeps every row at its
// original fixed height — long names no longer wrap to two lines and bleed
// into neighbouring bars, and the row spacing/height never changes based on
// how many categories there are.
function AnomalyTick({ x, y, payload }) {
  return (
    <text x={x} y={y} dy={4} textAnchor="end" fontSize={12} fill="#5B6B7B">
      <title>{payload.value}</title>
      {truncateLabel(payload.value)}
    </text>
  );
}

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
        <div className="flex flex-col items-center justify-center gap-2 py-10 text-muted">
          <Inbox className="h-8 w-8 text-line" />
          <p className="text-sm">No anomalies detected.</p>
        </div>
      ) : (
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} layout="vertical" margin={{ left: 8, right: 24 }}>
              <XAxis type="number" hide />
              <YAxis
                type="category"
                dataKey="name"
                width={130}
                interval={0}
                tick={<AnomalyTick />}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip
                cursor={{ fill: "rgba(14,124,107,0.06)" }}
                content={<ChartTip />}
              />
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

export function ResolutionChart({ summary }) {
  const raw = summary?.by_resolution || {};
  const data = Object.entries(raw).map(([name, value]) => ({
    key: name,
    name: humanize(name),
    value,
  }));
  const total = data.reduce((s, d) => s + d.value, 0);
  const [hovering, setHovering] = React.useState(false);

  return (
    <Panel>
      <SectionTitle eyebrow="Outcome" title="Resolution mix" />
      {total === 0 ? (
        <div className="flex flex-col items-center justify-center gap-2 py-10 text-muted">
          <Inbox className="h-8 w-8 text-line" />
          <p className="text-sm">Nothing reconciled yet.</p>
        </div>
      ) : (
        <div className="flex items-center gap-6">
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
                  onMouseEnter={() => setHovering(true)}
                  onMouseLeave={() => setHovering(false)}
                >
                  {data.map((d) => (
                    <PieCell
                      key={d.key}
                      fill={RES_COLORS[d.key] || "#94A3B8"}
                    />
                  ))}
                </Pie>
                <Tooltip content={<ChartTip />} />
              </PieChart>
            </ResponsiveContainer>
            {}
            {/* Fades out on hover instead of fighting the tooltip for the
                same spot — the donut's hole is smaller than the tooltip
                box, so the two would otherwise overlap no matter where the
                tooltip is anchored. */}
            <div
              className={`pointer-events-none absolute inset-0 flex flex-col items-center justify-center transition-opacity duration-150 ${
                hovering ? "opacity-0" : "opacity-100"
              }`}
            >
              <span className="nums font-display text-2xl font-bold text-ink">
                {total.toLocaleString("en-IN")}
              </span>
              <span className="text-[11px] uppercase tracking-wide text-muted">
                records
              </span>
            </div>
          </div>
          <ul className="flex-1 space-y-2.5">
            {data.map((d) => (
              <li
                key={d.key}
                className="flex items-center justify-between rounded-lg px-2.5 py-1.5 text-sm transition-colors hover:bg-canvas"
              >
                <span className="flex items-center gap-2.5 text-ink">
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