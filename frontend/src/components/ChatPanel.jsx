import React, { useRef, useState, useEffect } from "react";
import { api } from "../api.js";
import { VerificationBadge, SourceBadge, Spinner } from "./ui.jsx";
import {
  MessageCircle,
  Send,
  Bot,
  User,
  AlertTriangle,
  ToggleLeft,
  ToggleRight,
} from "lucide-react";

export default function ChatPanel({ recordId }) {
  const [messages, setMessages] = useState([]); 
  const [input, setInput] = useState("");
  const [live, setLive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const endRef = useRef(null);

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
    <div className="rounded-xl border border-line bg-panel p-4 transition-shadow duration-200 hover:shadow-card">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-start gap-2.5">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-guardian/10 text-guardian">
            <MessageCircle className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-ink">
              Ask about this record
            </h3>
            <p className="mt-0.5 text-xs text-muted">
              Answers traced to computed evidence. Untraceable figures are withheld.
            </p>
          </div>
        </div>
        <button
          onClick={() => setLive((v) => !v)}
          className="flex shrink-0 items-center gap-1.5 rounded-full border border-line bg-canvas px-2.5 py-1 text-xs text-muted transition-colors hover:border-model/30 hover:text-ink"
        >
          {live ? (
            <ToggleRight className="h-4 w-4 text-model" />
          ) : (
            <ToggleLeft className="h-4 w-4" />
          )}
          <span className={live ? "font-medium text-model" : ""}>Model</span>
        </button>
      </div>

      <div className="mt-3 space-y-3">
        {messages.length === 0 && !busy && (
          <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-line px-3 py-5 text-center text-muted">
            <Bot className="h-6 w-6 text-line" />
            <p className="text-xs">
              Try "Why was this flagged?" or "What should a human check?"
            </p>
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
        <div className="mt-3 flex items-start gap-2 rounded-lg border border-amber/30 bg-amber/[0.06] p-3 text-sm text-amber">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>Couldn't get an answer ({error}).</span>
        </div>
      )}

      <div className="mt-3 flex items-end gap-2">
        <textarea
          rows={1}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Ask a question about this record…"
          className="min-h-[42px] flex-1 resize-none rounded-lg border border-line bg-canvas px-3 py-2.5 text-sm text-ink placeholder:text-muted/70 transition-colors focus:border-guardian focus:outline-none focus:ring-2 focus:ring-guardian/20"
        />
        <button
          onClick={send}
          disabled={busy || !input.trim()}
          className="flex h-[42px] w-[42px] shrink-0 items-center justify-center rounded-lg bg-guardian text-white shadow-card transition-all duration-200 hover:bg-guardian/90 hover:shadow-card-hover disabled:opacity-50"
          aria-label="Send message"
        >
          <Send className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}

function ChatBubble({ msg }) {
  if (msg.role === "user") {
    return (
      <div className="flex justify-end animate-fade-in">
        <div className="flex max-w-[85%] items-start gap-2">
          <div className="rounded-2xl rounded-br-sm bg-ink px-3.5 py-2 text-sm text-white">
            {msg.content}
          </div>
          <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-ink/10 text-ink">
            <User className="h-3 w-3" />
          </div>
        </div>
      </div>
    );
  }
  const meta = msg.meta || {};
  return (
    <div className="flex justify-start animate-fade-in">
      <div className="flex max-w-[90%] items-start gap-2">
        <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-guardian/10 text-guardian">
          <Bot className="h-3 w-3" />
        </div>
        <div className="rounded-2xl rounded-bl-sm border border-line bg-canvas px-3.5 py-2.5">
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
    </div>
  );
}
