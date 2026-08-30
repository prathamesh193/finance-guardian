import React, { useRef, useState, useEffect } from "react";
import { api } from "../api.js";
import { VerificationBadge, SourceBadge, Spinner } from "./ui.jsx";

// Grounded Q&A over a single record. Every assistant reply is checked against
// the same computed tool facts the investigation used, so the badge on each
// answer is truthful — a "Deterministic" reply with a withheld note means the
// model's text failed verification and was replaced.
export default function ChatPanel({ recordId }) {
  const [messages, setMessages] = useState([]); // {role, content, meta?}
  const [input, setInput] = useState("");
  const [live, setLive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const endRef = useRef(null);

  // Reset the thread whenever the drawer switches to a different record.
  useEffect(() => {
    setMessages([]);
    setInput("");
    setError(null);
  }, [recordId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  const send = async () => {
    const question = input.trim();
    if (!question || busy) return;
    setError(null);
    setInput("");
    const history = messages.map((m) => ({ role: m.role, content: m.content }));
    setMessages((m) => [...m, { role: "user", content: question }]);
    setBusy(true);
    try {
      const res = await api.chat(recordId, question, history, live);
      setMessages((m) => [
        ...m,
        {
          role: "assistant",
          content: res.answer,
          meta: {
            source: res.finding_source,
            verification: res.verification,
            withheldReason: res.withheld_reason,
            usedLlm: res.used_llm,
            provider: res.provider,
            elapsed: res.elapsed_seconds,
          },
        },
      ]);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const onKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  };

  return (
    <div className="rounded-xl border border-line bg-panel p-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h3 className="mb-1 font-mono text-[11px] uppercase tracking-[0.16em] text-muted">
            Ask about this record
          </h3>
          <p className="text-xs text-muted">
            Answers are traced to the computed evidence. Untraceable figures are withheld.
          </p>
        </div>
        <label className="flex shrink-0 items-center gap-1.5 text-xs text-muted">
          <input
            type="checkbox"
            checked={live}
            onChange={(e) => setLive(e.target.checked)}
            className="accent-model"
          />
          Use model
        </label>
      </div>

      <div className="mt-3 space-y-3">
        {messages.length === 0 && !busy && (
          <div className="rounded-lg border border-dashed border-line px-3 py-4 text-center text-xs text-muted">
            Try “Why was this flagged?” or “What should a human check?”
          </div>
        )}
        {messages.map((m, i) => (
          <ChatBubble key={i} msg={m} />
        ))}
        {busy && (
          <div className="flex justify-start">
            <div className="rounded-2xl rounded-bl-sm border border-line bg-canvas px-3.5 py-2.5">
              <Spinner label={live ? "Model is answering & verifying…" : "Checking the evidence…"} />
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      {error && (
        <div className="mt-3 rounded-lg border border-amber/30 bg-amber/[0.06] p-3 text-sm text-amber">
          Couldn’t get an answer ({error}).
        </div>
      )}

      <div className="mt-3 flex items-end gap-2">
        <textarea
          rows={1}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Ask a question about this record…"
          className="min-h-[42px] flex-1 resize-none rounded-lg border border-line bg-canvas px-3 py-2.5 text-sm text-ink placeholder:text-muted/70 focus:border-guardian focus:outline-none"
        />
        <button
          onClick={send}
          disabled={busy || !input.trim()}
          className="h-[42px] shrink-0 rounded-lg bg-guardian px-4 text-sm font-semibold text-white shadow-card transition hover:bg-guardian/90 disabled:opacity-50"
        >
          Ask
        </button>
      </div>
    </div>
  );
}

function ChatBubble({ msg }) {
  if (msg.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-ink px-3.5 py-2 text-sm text-white">
          {msg.content}
        </div>
      </div>
    );
  }
  const meta = msg.meta || {};
  return (
    <div className="flex justify-start">
      <div className="max-w-[90%] rounded-2xl rounded-bl-sm border border-line bg-canvas px-3.5 py-2.5">
        <p className="whitespace-pre-wrap text-sm text-ink">{msg.content}</p>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <SourceBadge source={meta.source} />
          <VerificationBadge verification={meta.verification} withheldReason={meta.withheldReason} />
          {meta.usedLlm && meta.elapsed != null && (
            <span className="nums text-[11px] text-muted">{meta.elapsed}s</span>
          )}
        </div>
        {meta.withheldReason && (
          <p className="mt-1.5 text-[11px] leading-snug text-withheld">
            Model text withheld: {meta.withheldReason}. Showing the deterministic answer instead.
          </p>
        )}
      </div>
    </div>
  );
}
