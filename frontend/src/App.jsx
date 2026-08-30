import React, { useEffect, useState } from "react";
import { api } from "./api.js";
import Header from "./components/Header.jsx";
import MetricCards from "./components/MetricCards.jsx";
import { AnomalyChart, ResolutionChart } from "./components/Charts.jsx";
import ExceptionsTable from "./components/ExceptionsTable.jsx";
import DetailPanel from "./components/DetailPanel.jsx";
import AuditTrail from "./components/AuditTrail.jsx";

const TABS = [
  { id: "overview", label: "Overview" },
  { id: "audit", label: "Audit trail" },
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
          <div className="rounded-xl border border-withheld/30 bg-withheld/[0.06] p-6 text-sm text-withheld">
            <p className="font-semibold">Couldn’t reach the Finance Guardian API.</p>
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
              {TABS.map((t) => (
                <button
                  key={t.id}
                  onClick={() => setTab(t.id)}
                  className={`-mb-px border-b-2 px-4 py-2 text-sm font-medium transition ${
                    tab === t.id
                      ? "border-guardian text-ink"
                      : "border-transparent text-muted hover:text-ink"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>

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
          </>
        )}
      </main>

      <DetailPanel recordId={selected} onClose={() => setSelected(null)} />

      <footer className="mx-auto max-w-[1400px] px-6 py-8 text-center text-xs text-muted sm:px-8">
        Finance Guardian · deterministic engine + verified AI agent · Razorpay AI Buildathon
      </footer>
    </div>
  );
}

function LoadingState() {
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {Array.from({ length: 4 }).map((_, i) => (
        <div
          key={i}
          className="h-28 animate-pulse rounded-xl border border-line bg-panel shadow-card"
        />
      ))}
    </div>
  );
}
