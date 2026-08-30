"""Grounded Q&A over a single investigated record.

The dashboard's investigation drawer lets a controller *ask* about a flagged
record in natural language. Those questions are answered under the same contract
as the investigator: the model may phrase the answer, but every figure and
identifier it states is verified against the tool output that was actually
computed. If the answer can't be traced, the model's text is withheld and a
deterministic answer is returned instead — so a chat reply can never smuggle in
an unverified number.

The core, :func:`answer_chat`, takes plain data (evidence, known ids, a provider)
rather than the FastAPI service, so it is unit-testable with a MockProvider and
needs no network.
"""

from __future__ import annotations

import json
import time
from typing import List, Optional

from .audit import AuditLog
from .provider import LLMProvider, OfflineProvider, describe_provider
from .verification import verify_finding

CHAT_SYSTEM = """You are a finance controller's investigation assistant, answering
questions about a single reconciliation record.

Rules:
1. Answer only from the EVIDENCE provided. Every figure or record id you state must
   appear in it verbatim — do not compute or estimate numbers yourself.
2. The deterministic engine has already decided this record's fate; explain and
   inform, do not overturn it.
3. Never invent record identifiers.
4. If the evidence does not answer the question, say so and suggest what a human
   should check. Keep answers to 1-4 sentences of plain language.

Every answer is automatically checked against the computed data; an untraceable
figure causes it to be discarded."""

_MAX_HISTORY = 8

def _split_sentences(text: str) -> List[str]:
    out, buf = [], ""
    for ch in text or "":
        buf += ch
        if ch in ".!?" and len(buf.strip()) > 1:
            out.append(buf.strip())
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def _offline_answer(question: str, deterministic_answer: str) -> str:
    """A useful answer with no LLM: route the question to the most relevant part
    of the deterministic finding, falling back to the whole thing. The finding is
    itself built from verified facts, so whatever we return already traces."""
    q = (question or "").lower()
    sentences = _split_sentences(deterministic_answer)
    if any(w in q for w in ("recommend", "should", "action", "next", "fix", "what do")):
        rec = [s for s in sentences if s.lower().startswith("recommended action")]
        if rec:
            return rec[0]
    if any(w in q for w in ("amount", "difference", "delta", "mismatch", "how much",
                            "figure", "fee", "tax", "gap", "short")):
        money = [s for s in sentences
                 if any(c.isdigit() for c in s) and not s.lower().startswith("recommended action")]
        if money:
            return " ".join(money)
    return deterministic_answer or "No evidence was gathered for this record."


def build_chat_prompt(record_ctx: dict, evidence_json: str, history, question: str) -> str:
    convo = ""
    for turn in (history or [])[-_MAX_HISTORY:]:
        who = "User" if turn.get("role") == "user" else "Assistant"
        convo += "{}: {}\n".format(who, (turn.get("content") or "").strip())
    convo = convo.strip() or "(no prior messages)"
    return """RECORD
  id:              {rid}
  type:            {rtype}
  engine found:    {anomaly}
  engine decision: {resolution} (confidence {confidence})

EVIDENCE (tool results — cite figures and ids from here verbatim)
{evidence}

CONVERSATION SO FAR
{convo}

QUESTION
{question}

Answer in plain prose (not JSON), 1-4 sentences.""".format(
        rid=record_ctx.get("record_id"), rtype=record_ctx.get("record_type"),
        anomaly=record_ctx.get("anomaly"), resolution=record_ctx.get("resolution"),
        confidence=record_ctx.get("confidence"), evidence=evidence_json,
        convo=convo, question=(question or "").strip())


def answer_chat(*, record_ctx: dict, tool_results: list, deterministic_answer: str,
                known_ids, resolution, provider: Optional[LLMProvider], question: str,
                history=None, audit: Optional[AuditLog] = None) -> dict:
    """Answer one question about a record and return a verified reply.

    Offline (or no provider) → the deterministic finding, routed to the question.
    Live → the model's prose, but only if :func:`verify_finding` can trace every
    figure and id it states; otherwise the model text is withheld and the
    deterministic answer is returned with a ``withheld_reason``.
    """
    started = time.perf_counter()
    history = history or []
    rid = record_ctx.get("record_id", "")
    if audit is not None:
        audit.append("user", "chat_question", rid, chars=len(question or ""))

    withheld_reason = None

    if provider is None or isinstance(provider, OfflineProvider):
        answer = _offline_answer(question, deterministic_answer)
        source, used_llm = "deterministic", False
        report = verify_finding(answer, tool_results, known_ids, resolution)
    else:
        evidence_json = json.dumps(tool_results, indent=2, default=str)[:12000]
        prompt = build_chat_prompt(record_ctx, evidence_json, history, question)
        if audit is not None:
            audit.append("agent", "chat_llm_request", rid, prompt_chars=len(prompt))
        resp = provider.complete(prompt, system=CHAT_SYSTEM)
        if audit is not None:
            audit.append("agent", "chat_llm_response", rid, **resp.as_dict())
        used_llm = True
        if not resp.ok or not (resp.text or "").strip():
            answer, source = deterministic_answer, "deterministic"
            withheld_reason = "LLM unavailable: {}".format(resp.error or "empty response")
            report = verify_finding(answer, tool_results, known_ids, resolution)
        else:
            candidate = resp.text.strip()
            report = verify_finding(candidate, tool_results, known_ids, resolution)
            if audit is not None:
                audit.append("verifier", "chat_claims_verified", rid, **report.as_dict())
            if report.trustworthy:
                answer, source = candidate, "model"
            else:
                # Present the deterministic answer, but keep the model's report so
                # the UI can show *why* its text was withheld.
                answer, source = deterministic_answer, "deterministic"
                withheld_reason = report.summary_line()

    result = {
        "answer": answer,
        "finding_source": source,
        "used_llm": used_llm,
        "withheld_reason": withheld_reason,
        "provider": describe_provider(provider) if provider else "offline",
        "model": getattr(provider, "model", ""),
        "verification": report.as_dict(),
        "elapsed_seconds": round(time.perf_counter() - started, 2),
    }
    if audit is not None:
        audit.append("agent", "chat_answer", rid, source=source,
                     used_llm=used_llm, withheld=bool(withheld_reason))
    return result


__all__ = ["answer_chat", "build_chat_prompt", "CHAT_SYSTEM"]
