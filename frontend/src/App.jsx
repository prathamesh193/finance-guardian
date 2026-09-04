import React, { useEffect, useState } from "react";
import { api } from "./api.js";
import Header from "./components/Header.jsx";
import MetricCards from "./components/MetricCards.jsx";
import { AnomalyChart, ResolutionChart } from "./components/Charts.jsx";
import ExceptionsTable from "./components/ExceptionsTable.jsx";
import DetailPanel from "./components/DetailPanel.jsx";
import AuditTrail from "./components/AuditTrail.jsx";
import { LayoutDashboard, ScrollText } from "lucide-react";

const TABS = [
  { id: "overview", label: "Overview", Icon: LayoutDashboard },
  { id: "audit", label: "Audit trail", Icon: ScrollText },
];

export default function App() {
  const [health, setHealth] = useState(null);
  const [summary, setSummary] = useState(null);
  const [exceptions, setExceptions] = useState([]);
  const [audit, setAudit] = useState(null);
  const [selected, setSelected] = useState(null);
  const [tab, setTab] = useState("overview");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [h, s, ex, au] = await Promise.all([
          api.health().catch(() => null),
          api.summary(),
          api.exceptions(),
          api.audit(),
        ]);
        if (!alive) return;
        setHealth(h);
        setSummary(s);
        setExceptions(ex);
        setAudit(au);
      } catch (e) {
        if (alive) setError(e.message);
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  return (
    <div className="min-h-screen">
      <Header health={health} />

      <main className="mx-auto max-w-[1400px] px-6 py-6 sm:px-8">
        {error ? (
          <div className="animate-fade-in rounded-xl border border-withheld/30 bg-withheld/[0.06] p-6 text-sm text-withheld">
            <p className="font-semibold">Couldn't reach the Finance Guardian API.</p>
            <p className="mt-1">{error}</p>
            <p className="mt-2 text-muted">
              Start it with <code className="font-mono">python scripts/serve.py</code>, then reload.
            </p>
          </div>
        ) : loading ? (
          <LoadingState />
        ) : (
          <>
            <div className="mb-6 flex gap-1 border-b border-line">
              {TABS.map((t) => {
                const active = tab === t.id;
                return (
                  <button
                    key={t.id}
                    onClick={() => setTab(t.id)}
                    className={`-mb-px flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition-all duration-200 ${
                      active
                        ? "border-guardian text-ink"
                        : "border-transparent text-muted hover:text-ink"
                    }`}
                  >
                    <t.Icon className={`h-4 w-4 ${active ? "text-guardian" : ""}`} />
                    {t.label}
                  </button>
                );
              })}
            </div>

            <div className="animate-fade-in">
              {tab === "overview" ? (
                <div className="space-y-6">
                  <MetricCards summary={summary} audit={audit} />
                  <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                    <AnomalyChart summary={summary} />
                    <ResolutionChart summary={summary} />
                  </div>
                  <ExceptionsTable
                    rows={exceptions}
                    selectedId={selected}
                    onSelect={setSelected}
                  />
                </div>
              ) : (
                <AuditTrail audit={audit} />
              )}
            </div>
          </>
        )}
      </main>

      <DetailPanel recordId={selected} onClose={() => setSelected(null)} />

      <footer className="mx-auto max-w-[1400px] border-t border-line/50 px-6 py-8 sm:px-8">
        <div className="flex flex-col items-center gap-1 text-xs text-muted">
          <span className="font-display font-semibold tracking-tight text-ink/40">
            Finance Guardian
          </span>
          <span>deterministic engine + verified AI agent · Razorpay AI Buildathon</span>
        </div>
      </footer>
    </div>
  );
}

function LoadingState() {
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <div
            key={i}
            className="rounded-xl border border-line bg-panel p-5 shadow-card"
            style={{ animationDelay: `${i * 80}ms` }}
          >
            <div className="skeleton h-3 w-24 rounded" />
            <div className="skeleton mt-4 h-8 w-20 rounded" />
            <div className="skeleton mt-3 h-2 w-32 rounded" />
          </div>
        ))}
      </div>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {Array.from({ length: 2 }).map((_, i) => (
          <div
            key={i}
            className="rounded-xl border border-line bg-panel p-5 shadow-card"
          >
            <div className="skeleton h-3 w-20 rounded" />
            <div className="skeleton mt-2 h-5 w-36 rounded" />
            <div className="skeleton mt-6 h-48 w-full rounded-lg" />
          </div>
        ))}
      </div>
    </div>
  );
}
