"""Tests for the grounded investigation chat — all offline, no network, no key.

The chat layer answers a controller's free-text questions about one flagged
record. It reuses the investigation's computed evidence and the same
:func:`verify_finding` gate, so the guarantee is identical to the investigator's:
a model answer is shown only if every figure and id in it traces to the evidence;
otherwise it is withheld and the deterministic answer is returned. The tests that
matter are the adversarial ones — a fluent, wrong model answer must never reach
the user, even through the chat surface.

Run:  python -m pytest tests/test_chat.py
  or:  python tests/test_chat.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.agent import (
    AuditLog,
    HallucinatingProvider,
    Investigator,
    MockProvider,
    OfflineProvider,
    dataset_identifiers,
)
from backend.agent.chat import answer_chat, build_chat_prompt
from backend.evaluation import build_dataset
from backend.reconciliation import reconcile

# shared fixtures — generation and reconciliation are deterministic
_DATASET = build_dataset(400, seed=42)
_REPORT = reconcile(_DATASET)
_KNOWN_IDS = dataset_identifiers(_DATASET)


def _find(anomaly: str, record_type: str = "settlement"):
    section = {"settlement": "settlements", "bank_transaction": "bank_transactions",
               "payment": "payments"}[record_type]
    for r in _REPORT.results:
        if r.record_type != record_type:
            continue
        if _DATASET.ground_truth[section][r.record_id]["anomaly_type"] == anomaly:
            return r.record_id
    return None


def _target():
    return (_find("missing_bank_credit") or _find("amount_mismatch")
            or [r for r in _REPORT.results if r.resolution != "auto_match"][0].record_id)


def _context(record_id=None, provider=None):
    """Reconstruct the chat inputs the API supplies from a cached investigation."""
    record_id = record_id or _target()
    inv = Investigator(_DATASET, _REPORT,
                       provider=OfflineProvider("fixture")).investigate(record_id)
    c = inv.as_dict()
    return {
        "record_ctx": {k: c.get(k) for k in
                       ("record_id", "record_type", "anomaly", "resolution", "confidence")},
        "tool_results": [t.get("result") for t in c["tool_calls"]],
        "deterministic_answer": c["presented_finding"],
        "known_ids": _KNOWN_IDS,
        "resolution": c["resolution"],
    }


def _ask(question, provider, history=None, audit=None, **ctx_override):
    ctx = _context()
    ctx.update(ctx_override)
    return answer_chat(provider=provider, question=question,
                       history=history or [], audit=audit, **ctx)


# --------------------------------------------------------------------------- #
# 1. offline — a real answer with no LLM
# --------------------------------------------------------------------------- #
def test_offline_answer_is_deterministic_and_traceable():
    r = _ask("Why was this flagged?", OfflineProvider("off"))
    assert r["used_llm"] is False
    assert r["finding_source"] == "deterministic"
    assert len(r["answer"]) > 40
    assert r["verification"]["verdict"] in ("verified", "no_checkable_claims")
    assert r["withheld_reason"] is None


def test_no_provider_falls_back_to_offline():
    r = _ask("What happened here?", None)
    assert r["used_llm"] is False
    assert r["finding_source"] == "deterministic"


def test_offline_routes_action_questions_to_the_recommendation():
    r = _ask("What should I do next?", OfflineProvider("off"))
    assert "Recommended action" in r["answer"]


# --------------------------------------------------------------------------- #
# 2. grounded model answers pass; fabricated ones are withheld
# --------------------------------------------------------------------------- #
def test_grounded_model_answer_is_presented():
    ctx = _context()
    grounded = ctx["deterministic_answer"]  # built from facts -> must verify
    r = answer_chat(provider=MockProvider([grounded]),
                    question="Explain the discrepancy", history=[], **ctx)
    assert r["used_llm"] is True
    assert r["finding_source"] == "model"
    assert r["answer"] == grounded
    assert r["withheld_reason"] is None
    assert r["verification"]["verdict"] in ("verified", "no_checkable_claims")


def test_hallucinated_chat_answer_is_withheld_and_falls_back():
    """THE test: a fluent, wrong chat reply must not reach the controller."""
    lie = ("I traced it and the bank credited Rs 987654.32 against settlement "
           "setl_FAKEID123, so everything reconciles.")
    ctx = _context()
    r = answer_chat(provider=MockProvider([lie]),
                    question="How much was credited?", history=[], **ctx)
    assert r["finding_source"] == "deterministic", "fabricated answer must be withheld"
    assert r["answer"] == ctx["deterministic_answer"], "must fall back to the real answer"
    assert r["answer"] != lie
    assert r["withheld_reason"]
    assert r["verification"]["verdict"] in ("unsupported_claims", "contradicted")


def test_hallucinating_provider_is_withheld():
    r = _ask("Is this record fine?", HallucinatingProvider())
    assert r["finding_source"] == "deterministic"
    assert r["withheld_reason"]
    assert r["used_llm"] is True


def test_empty_model_reply_falls_back():
    r = _ask("Summarise this record.", MockProvider([""]))
    assert r["finding_source"] == "deterministic"
    assert r["withheld_reason"]
    assert len(r["answer"]) > 40


# --------------------------------------------------------------------------- #
# 3. prompt construction and audit
# --------------------------------------------------------------------------- #
def test_prompt_includes_record_evidence_and_history():
    ctx = _context()
    history = [{"role": "user", "content": "earlier question"},
               {"role": "assistant", "content": "earlier answer"}]
    prompt = build_chat_prompt(ctx["record_ctx"], "EVIDENCE_BLOB",
                               history, "the new question")
    assert ctx["record_ctx"]["record_id"] in prompt
    assert "EVIDENCE_BLOB" in prompt
    assert "earlier question" in prompt
    assert "the new question" in prompt


def test_every_chat_turn_is_audited_and_chain_holds():
    audit = AuditLog()
    _ask("Why was this flagged?", OfflineProvider("off"), audit=audit)
    actions = {e.action for e in audit.events}
    assert "chat_question" in actions
    assert "chat_answer" in actions
    ok, reason = audit.verify()
    assert ok, f"audit chain broken: {reason}"


def test_model_chat_audit_records_verification():
    audit = AuditLog()
    _ask("Anything wrong?", HallucinatingProvider(), audit=audit)
    actions = {e.action for e in audit.events}
    assert {"chat_llm_request", "chat_llm_response", "chat_claims_verified"} <= actions
    ok, _ = audit.verify()
    assert ok


def test_chat_result_is_json_serialisable():
    import json
    r = _ask("Why was this flagged?", OfflineProvider("off"))
    blob = json.dumps(r)
    assert len(blob) > 100


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok  {fn.__name__}")
    print(f"\nAll {len(fns)} chat tests passed.")
