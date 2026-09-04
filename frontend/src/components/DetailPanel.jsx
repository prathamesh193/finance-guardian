import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { Pill, Spinner } from "./ui.jsx";
import Finding, { ToolCall } from "./Finding.jsx";
import ChatPanel from "./ChatPanel.jsx";
import { X, Sparkles, Wrench } from "lucide-react";

// Slide-over drawer for one exception record. Loads the deterministic (offline)
// investigation immediately, and can run a live model investigation on demand.
export default function DetailPanel({ recordId, onClose }) {
  const [inv, setInv] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  // Live-run state, kept separate so a failed live run never destroys the
  // deterministic finding the user is already looking at.
  const [live, setLive] = useState(null);
  const [running, setRunning] = useState(false);
  const [liveError, setLiveError] = useState(null);

  useEffect(() => {
    if (!recordId) return;
    let alive = true;
    setLoading(true);
    setError(null);
    setInv(null);
    setLive(null);
    setLiveError(null);
    api
      .investigation(recordId)
      .then((d) => alive && setInv(d))
      .catch((e) => alive && setError(e.message))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [recordId]);

  const runLive = async () => {
    setRunning(true);
    setLiveError(null);
    setLive(null);
    try {
      const res = await api.investigateLive(recordId, 2);
      setLive(res);
    } catch (e) {
      setLiveError(e.message);
    } finally {
      setRunning(false);
    }
  };

  if (!recordId) return null;
  const open = Boolean(recordId);

  return (
    <>
      <div
        className="fixed inset-0 z-40 bg-ink/20 backdrop-blur-[2px] transition-opacity duration-200"
        onClick={onClose}
      />
      <aside
        className={`fixed inset-y-0 right-0 z-50 flex w-full max-w-xl flex-col bg-canvas shadow-drawer transition-transform duration-300 ease-out ${
          open ? "animate-slide-in-right" : "translate-x-full"
        }`}
      >
        <PanelHeader recordId={recordId} inv={inv} onClose={onClose} />
        <div className="flex-1 space-y-5 overflow-auto scroll-slim px-6 py-5">
          {loading && (
            <div className="space-y-3">
              <div className="skeleton h-4 w-32 rounded" />
              <div className="skeleton h-24 w-full rounded-lg" />
              <div className="skeleton h-4 w-48 rounded" />
              <div className="skeleton h-16 w-full rounded-lg" />
            </div>
          )}
          {error && (
            <div className="animate-fade-in rounded-lg border border-withheld/30 bg-withheld/[0.06] p-4 text-sm text-withheld">
              Couldn't load this record: {error}
            </div>
          )}
          {inv && <Body recordId={recordId} inv={inv} live={live} liveError={liveError} running={running} onRunLive={runLive} />}
        </div>
      </aside>
    </>
  );
}

function PanelHeader({ recordId, inv, onClose }) {
  return (
    <div className="flex items-start justify-between border-b border-line bg-panel px-6 py-4">
      <div>
        <div className="font-mono text-[11px] uppercase tracking-[0.16em] text-guardian">
          Investigation
        </div>
        <div className="mt-0.5 font-mono text-sm text-ink">{recordId}</div>
        {inv && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            <Pill tone="neutral">{inv.record_type}</Pill>
            <Pill tone="amber">{(inv.anomaly || "").replace(/_/g, " ")}</Pill>
            <Pill tone="red">{inv.resolution}</Pill>
          </div>
        )}
      </div>
      <button
        onClick={onClose}
        className="flex h-8 w-8 items-center justify-center rounded-lg border border-line bg-canvas text-muted transition-colors hover:bg-line/60 hover:text-ink"
        aria-label="Close"
      >
        <X className="h-4 w-4" />
      </button>
    </div>
  );
}

function SubHead({ children, icon: Icon }) {
  return (
    <h3 className="mb-2 flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.16em] text-muted">
      {Icon && <Icon className="h-3.5 w-3.5 text-guardian/60" />}
      {children}
    </h3>
  );
}

function Body({ recordId, inv, live, liveError, running, onRunLive }) {
  const liveInv = live?.investigation;
  return (
    <>
      <section>
        <SubHead>Deterministic finding</SubHead>
        <Finding inv={inv} />
      </section>

      <section>
        <SubHead icon={Wrench}>Evidence · {inv.tool_calls?.length || 0} tool calls</SubHead>
        {inv.tool_calls?.length ? (
          <div className="space-y-2">
            {inv.tool_calls.map((c, i) => (
              <ToolCall key={i} call={c} />
            ))}
          </div>
        ) : (
          <p className="text-sm text-muted">No tools were needed for this record.</p>
        )}
      </section>

      <section className="rounded-xl border border-model/25 bg-model/[0.04] p-4">
        <div className="flex items-center justify-between gap-3">
          <div>
            <SubHead icon={Sparkles}>Live AI investigation</SubHead>
            <p className="text-xs text-muted">
              Runs the model against the same verified tools. Findings are
              checked claim-by-claim before being shown. Can take 60–90s on the free tier.
            </p>
          </div>
          <button
            onClick={onRunLive}
            disabled={running}
            className="shrink-0 rounded-lg bg-model px-3.5 py-2 text-sm font-semibold text-white shadow-card transition-all duration-200 hover:bg-model/90 hover:shadow-card-hover disabled:opacity-60"
          >
            {running ? "Running…" : "Run live"}
          </button>
        </div>

        {running && (
          <div className="mt-3">
            <Spinner label="Model is investigating — gathering evidence and verifying claims…" />
          </div>
        )}

        {liveError && (
          <div className="mt-3 animate-fade-in rounded-lg border border-amber/30 bg-amber/[0.06] p-3 text-sm text-amber">
            The live run didn't complete ({liveError}). The deterministic finding
            above still stands — nothing was lost.
          </div>
        )}

        {liveInv && (
          <div className="mt-3 animate-fade-in space-y-2">
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
              <Pill tone="neutral">{live.provider}</Pill>
              <span className="nums">{live.elapsed_seconds}s</span>
              {live.audit?.summary && (
                <Pill tone={live.audit.summary.chain_valid ? "teal" : "red"}>
                  audit chain {live.audit.summary.chain_valid ? "intact" : "broken"}
                </Pill>
              )}
            </div>
            <Finding inv={liveInv} />
          </div>
        )}
      </section>

      <section>
        <SubHead>Investigation chat</SubHead>
        <ChatPanel recordId={recordId} />
      </section>
    </>
  );
}
