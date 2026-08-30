"""Tests for the investigation agent — all offline, no network, no API key.

The tests that matter most are the adversarial ones. It is easy to build an agent
that looks impressive when the model behaves; the question a finance reviewer will
ask is what happens when it *misbehaves*. So a :class:`MockProvider` is used to
simulate a model that fabricates a figure, cites a record that does not exist, and
declares a broken settlement clean — and each case asserts the finding is caught
and withheld.

Run:  python -m pytest tests/test_agent.py
  or:  python tests/test_agent.py
"""

from __future__ import annotations

import os
import sys
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.agent import (
    AuditLog,
    HallucinatingProvider,
    InvestigationTools,
    Investigator,
    MockProvider,
    OfflineProvider,
    dataset_identifiers,
    verify_finding,
)
from backend.agent.verification import ClaimStatus
from backend.evaluation import build_dataset
from backend.reconciliation import reconcile

# --------------------------------------------------------------------------- #
# shared fixture (built once — generation is deterministic)
# --------------------------------------------------------------------------- #
_DATASET = build_dataset(400, seed=42)
_REPORT = reconcile(_DATASET)


def _find(anomaly: str, record_type: str = "settlement") -> str | None:
    section = {"settlement": "settlements", "bank_transaction": "bank_transactions",
               "payment": "payments"}[record_type]
    for r in _REPORT.results:
        if r.record_type != record_type:
            continue
        if _DATASET.ground_truth[section][r.record_id]["anomaly_type"] == anomaly:
            return r.record_id
    return None


def _tools() -> InvestigationTools:
    return InvestigationTools(_DATASET, _REPORT, AuditLog())


# --------------------------------------------------------------------------- #
# 1. audit log — tamper evidence
# --------------------------------------------------------------------------- #
def test_audit_chain_valid_when_untouched():
    log = AuditLog()
    for i in range(5):
        log.append("agent", "tool_call", f"rec_{i}", tool="get_settlement")
    ok, reason = log.verify()
    assert ok and reason is None
    assert log.summary()["chain_valid"] is True


def test_audit_detects_edited_payload():
    log = AuditLog()
    log.append("agent", "tool_call", "rec_1", amount="100.00")
    log.append("agent", "tool_call", "rec_2", amount="200.00")
    log.events[0].payload["amount"] = "999999.00"   # silent edit
    ok, reason = log.verify()
    assert not ok and "altered" in reason


def test_audit_detects_deleted_event():
    log = AuditLog()
    for i in range(4):
        log.append("agent", "step", f"rec_{i}")
    del log.events[1]
    ok, reason = log.verify()
    assert not ok


def test_audit_survives_write_and_load(tmp_path=None):
    import tempfile
    log = AuditLog()
    for i in range(3):
        log.append("engine", "decision", f"rec_{i}", verdict="exception")
    with tempfile.TemporaryDirectory() as d:
        path = log.write(os.path.join(d, "audit.jsonl"))
        reloaded = AuditLog.load(path)
    assert len(reloaded) == 3
    ok, _ = reloaded.verify()
    assert ok, "chain must survive a serialisation round-trip"


# --------------------------------------------------------------------------- #
# 2. tools — deterministic, safe, audited
# --------------------------------------------------------------------------- #
def test_compare_amounts_is_exact():
    r = _tools().compare_amounts("44170.55", "44000.00")
    assert r["difference"] == "170.55"
    assert r["equal_within_tolerance"] is False


def test_unknown_tool_returns_error_not_exception():
    r = _tools().call("drop_database", {})
    assert "error" in r and "unknown tool" in r["error"]


def test_bad_arguments_are_handled():
    r = _tools().call("get_settlement", {"wrong_kwarg": "x"})
    assert "error" in r


def test_missing_record_returns_error():
    r = _tools().call("get_settlement", {"settlement_id": "setl_does_not_exist"})
    assert "error" in r


def test_every_tool_call_is_audited():
    t = _tools()
    t.call("compare_amounts", {"a": "1.00", "b": "2.00"})
    t.call("get_engine_verdict", {"record_id": "nope"})
    assert len(t.audit) == 2
    assert all(e.action == "tool_call" for e in t.audit.events)
    ok, _ = t.audit.verify()
    assert ok


def test_tools_do_not_mutate_the_dataset():
    before = [(s.settlement_id, s.net_amount, s.utr) for s in _DATASET.settlements]
    t = _tools()
    for sid in [s.settlement_id for s in _DATASET.settlements[:5]]:
        t.call("get_settlement", {"settlement_id": sid})
        t.call("recompute_settlement", {"settlement_id": sid})
        t.call("find_candidate_bank_credits", {"settlement_id": sid})
    after = [(s.settlement_id, s.net_amount, s.utr) for s in _DATASET.settlements]
    assert before == after, "investigation tools must be read-only"


def test_missing_bank_credit_yields_no_candidates():
    sid = _find("missing_bank_credit")
    if sid is None:
        return
    r = _tools().find_candidate_bank_credits(sid)
    assert r["candidate_count"] == 0
    assert "missing" in r["interpretation"]


def test_ambiguous_settlement_yields_multiple_candidates():
    sid = _find("ambiguous_match")
    if sid is None:
        return
    r = _tools().find_candidate_bank_credits(sid)
    assert r["candidate_count"] >= 2
    assert "multiple" in r["interpretation"]


def test_recompute_detects_broken_settlement():
    sid = _find("refund_not_reflected") or _find("amount_mismatch")
    if sid is None:
        return
    r = _tools().recompute_settlement(sid)
    assert "formula" in r and "recomputed_net" in r


def test_recompute_payment_charges_flags_a_bad_fee():
    pid = _find("fee_discrepancy", "payment")
    if pid is None:
        return
    r = _tools().recompute_payment_charges(pid)
    assert r["all_checks_passed"] is False
    assert r["fee_recorded"] != r["fee_expected"]
    assert r["contracted_fee_rate"] != "unknown"


def test_duplicate_payment_order_lookup_finds_both_charges():
    pid = _find("duplicate_payment", "payment")
    if pid is None:
        return
    t = _tools()
    order_id = t.get_payment(pid)["order_id"]
    r = t.find_payments_for_order(order_id)
    assert r["payment_count"] >= 2
    assert pid in [p["payment_id"] for p in r["payments"]]
    assert "charged" in r["interpretation"]


def test_clean_order_is_not_reported_as_duplicate():
    """The tool must be able to exonerate, not only accuse."""
    t = _tools()
    clean = next(r for r in _REPORT.results
                 if r.record_type == "payment" and r.resolution == "auto_match")
    order_id = t.get_payment(clean.record_id)["order_id"]
    r = t.find_payments_for_order(order_id)
    assert r["payment_count"] == 1
    assert "no duplicate" in r["interpretation"]


def test_unknown_bank_credit_has_no_explaining_settlement():
    tid = _find("unknown_bank_credit", "bank_transaction")
    if tid is None:
        return
    r = _tools().find_candidate_settlements(tid)
    assert r["candidate_count"] == 0
    assert "another account" in r["interpretation"]


def test_settlement_lookup_reports_where_a_payment_landed():
    t = _tools()
    settled = next(p for p in _DATASET.settlements[0].payment_ids
                   if p in _DATASET.payment_by_id)
    r = t.find_settlements_for_payment(settled)
    assert r["found_in_settlement"] == _DATASET.settlements[0].settlement_id
    assert "settled in" in r["interpretation"]


def test_every_registered_tool_is_actually_implemented():
    """Guards against a spec/implementation drift the model would hit at runtime."""
    from backend.agent.tools import TOOL_NAMES
    t = _tools()
    missing = [n for n in TOOL_NAMES if not callable(getattr(t, n, None))]
    assert not missing, f"advertised but not implemented: {missing}"


# --------------------------------------------------------------------------- #
# 3. verification — the adversarial cases
# --------------------------------------------------------------------------- #
def test_fabricated_amount_is_flagged():
    facts = [{"net_amount": "44170.55", "credit": "44000.00"}]
    report = verify_finding("The shortfall was Rs 987654.32 on this payout.", facts)
    assert not report.trustworthy
    assert report.verdict == "unsupported_claims"
    assert report.unsupported[0].text == "987654.32"


def test_amount_present_in_tool_output_is_accepted():
    facts = [{"net_amount": "44170.55"}]
    report = verify_finding("The settlement net was Rs 44,170.55.", facts)
    assert report.trustworthy, [c.as_dict() for c in report.claims]


def test_rounded_restatement_is_accepted():
    """A model writing Rs 44,170 for 44,170.00 is being readable, not wrong."""
    facts = [{"net_amount": "44170.00"}]
    report = verify_finding("Roughly Rs 44,170 was credited.", facts)
    assert report.trustworthy


def test_nonexistent_record_id_is_contradiction():
    report = verify_finding("Compare against setl_TOTALLYFAKE99 for context.",
                            [{"settlement_id": "setl_REAL01"}],
                            known_ids={"setl_REAL01"})
    assert report.verdict == "contradicted"
    assert any(c.kind == "identifier" for c in report.contradicted)


def test_clean_conclusion_on_flagged_record_is_contradiction():
    report = verify_finding("Reviewed and there is no discrepancy here.", [{"x": "1.00"}],
                            engine_resolution="exception")
    assert report.verdict == "contradicted"
    assert any(c.kind == "conclusion" for c in report.contradicted)


def test_prose_integers_are_not_treated_as_money():
    """Guards against a noisy verifier — the failure mode that gets safety layers ignored."""
    report = verify_finding("There were 2 payments over 3 days, across 12 methods.", [{}])
    assert report.trustworthy
    assert all(c.kind != "amount" for c in report.claims)


def test_vague_narrative_is_not_labelled_verified():
    """No figures and no ids means nothing was confirmed — don't imply otherwise."""
    report = verify_finding("Something looks off; a human should probably take a look.",
                            [{"net_amount": "44170.55"}])
    assert report.verdict == "no_checkable_claims"
    assert report.trustworthy, "safe to show..."
    assert not report.has_traceable_claims, "...but not evidenced"


def test_evidenced_narrative_is_labelled_verified():
    report = verify_finding("Settlement setl_REAL01 shows a net of Rs 44,170.55.",
                            [{"settlement_id": "setl_REAL01", "net_amount": "44170.55"}],
                            known_ids={"setl_REAL01"})
    assert report.verdict == "verified"
    assert report.has_traceable_claims


def test_protocol_vocabulary_is_not_flagged_as_a_fabricated_id():
    """The agent's own words (call_tool, tool names) look id-shaped but aren't records.

    Regression: the model routinely writes "I called get_settlement" and the action
    protocol uses call_tool; neither must be mistaken for a fabricated record id and
    withhold an otherwise-correct finding.
    """
    text = ("I used get_settlement and compare_amounts on setl_REAL01; the net of "
            "Rs 44,170.55 matches. The action call_tool gathered this evidence.")
    report = verify_finding(text, [{"settlement_id": "setl_REAL01", "net_amount": "44170.55"}],
                            known_ids={"setl_REAL01"}, engine_resolution="escalate")
    assert report.verdict == "verified", [c.as_dict() for c in report.claims]
    assert not any(c.text in ("call_tool", "get_settlement") for c in report.contradicted)


def test_tool_call_json_is_not_mined_for_fake_ids():
    """A raw tool-call JSON must not yield fabricated-id contradictions from call_tool."""
    text = ('{"action": "call_tool", "tool": "get_settlement", '
            '"args": {"settlement_id": "setl_REAL01"}}')
    report = verify_finding(text, [{"settlement_id": "setl_REAL01"}],
                            known_ids={"setl_REAL01"}, engine_resolution="escalate")
    assert not report.contradicted, [c.as_dict() for c in report.contradicted]


def test_fabricated_id_with_a_real_prefix_is_still_caught():
    """The prefix rule must stay strict where it matters: setl_FAKE uses a real prefix."""
    report = verify_finding("Cross-checked against setl_VERIFIED0000.",
                            [{"settlement_id": "setl_REAL01"}],
                            known_ids={"setl_REAL01"}, engine_resolution="escalate")
    assert report.verdict == "contradicted"
    assert any(c.text == "setl_VERIFIED0000" for c in report.contradicted)


def test_dataset_identifiers_cover_all_record_types():
    ids = dataset_identifiers(_DATASET)
    assert _DATASET.settlements[0].settlement_id in ids
    assert _DATASET.payments[0].payment_id in ids
    assert _DATASET.bank_transactions[0].transaction_id in ids


# --------------------------------------------------------------------------- #
# 4. investigator — end to end, offline
# --------------------------------------------------------------------------- #
def _target() -> str:
    return (_find("missing_bank_credit") or _find("amount_mismatch")
            or [r for r in _REPORT.results if r.resolution != "auto_match"][0].record_id)


def test_offline_mode_still_produces_a_finding():
    """No LLM, no network, no key — the demo must still say something true."""
    inv = Investigator(_DATASET, _REPORT, provider=OfflineProvider("test")).investigate(_target())
    assert inv.used_llm is False
    assert inv.finding_source == "deterministic"
    assert len(inv.presented_finding) > 40
    assert inv.anomaly and inv.resolution
    assert "Recommended action" in inv.presented_finding


def test_verified_model_finding_is_presented():
    target = _target()
    text = (f"Settlement {target} could not be matched to any bank credit within the "
            f"configured window, so it was held for review rather than reconciled.")
    inv = Investigator(_DATASET, _REPORT, provider=MockProvider([text])).investigate(target)
    assert inv.used_llm is True
    assert inv.trusted, inv.verification.as_dict()
    assert inv.verification.verdict == "verified", "citing a real id should be traceable"
    assert inv.finding_source == "model"
    assert inv.presented_finding == text


def test_hallucinating_model_is_caught_and_withheld():
    """THE test: a fluent, plausible, wrong answer must not reach the user."""
    lie = ("I traced the payout and confirmed the bank credited Rs 987654.32 "
           "against settlement setl_FAKEID123, so everything reconciles.")
    inv = Investigator(_DATASET, _REPORT, provider=MockProvider([lie])).investigate(_target())
    assert inv.llm_finding == lie, "the raw claim should still be recorded"
    assert not inv.trusted, "verification failed to catch a fabricated finding"
    assert inv.presented_finding != lie, "fabricated finding must not be presented"
    assert inv.finding_source == "deterministic"
    assert inv.withheld_reason
    assert "Recommended action" in inv.presented_finding, "must fall back to a real answer"
    # both the fabricated figure and the fabricated id must be named in the report
    flagged = {c.text for c in inv.verification.unsupported + inv.verification.contradicted}
    assert "987654.32" in flagged
    assert "setl_FAKEID123" in flagged


def test_withheld_finding_never_serialises_as_verified():
    """Regression guard: a discarded hallucination must not look approved in JSON."""
    lie = "Confirmed: the bank credited Rs 987654.32 and the payout is fine."
    inv = Investigator(_DATASET, _REPORT, provider=MockProvider([lie])).investigate(_target())
    blob = inv.as_dict()
    assert blob["trusted"] is False
    assert blob["finding_source"] == "deterministic"
    assert blob["withheld_reason"]
    assert blob["verification"]["verdict"] != "verified"


def test_hallucination_is_withheld_across_the_entire_queue():
    """The guarantee, stated at scale: not one fabricated finding gets through.

    A sampled version of this test could pass by luck. Running the adversarial
    model over every withheld record is what makes the claim meaningful.
    """
    investigator = Investigator(_DATASET, _REPORT, provider=HallucinatingProvider())
    results = investigator.investigate_queue()
    assert len(results) >= 20, "queue too small for this to prove anything"
    leaked = [i.record_id for i in results if i.finding_source == "model"]
    assert not leaked, f"fabricated findings reached the user for: {leaked[:5]}"
    assert all(i.withheld_reason for i in results)
    # and every one still produced a usable answer for the human
    assert all("Recommended action" in i.presented_finding for i in results)


def test_audit_chain_survives_the_entire_adversarial_queue():
    audit = AuditLog()
    Investigator(_DATASET, _REPORT, provider=HallucinatingProvider(),
                 audit=audit).investigate_queue()
    ok, reason = audit.verify()
    assert ok, f"audit chain broken after a full run: {reason}"
    assert len(audit) > 100


def test_empty_model_reply_falls_back():
    inv = Investigator(_DATASET, _REPORT, provider=MockProvider([""])).investigate(_target())
    assert not inv.trusted, "no model finding means nothing was trusted"
    assert inv.finding_source == "deterministic"
    assert inv.withheld_reason
    assert len(inv.presented_finding) > 40


def test_model_may_request_a_tool_then_conclude():
    sid = _target()
    scripted = [
        '{"action":"call_tool","tool":"compare_amounts","args":{"a":"10.00","b":"4.00"},'
        '"why":"check the gap"}',
        '{"action":"final","finding":"The record was withheld from auto-resolution '
        'pending human confirmation."}',
    ]
    inv = Investigator(_DATASET, _REPORT, provider=MockProvider(scripted)).investigate(sid)
    model_calls = [t for t in inv.tool_calls if t.requested_by == "model"]
    assert len(model_calls) == 1
    assert model_calls[0].tool == "compare_amounts"
    assert inv.steps_used == 2
    assert inv.trusted


def test_tool_loop_is_bounded():
    """A model that only ever asks for tools must not spin forever."""
    forever = '{"action":"call_tool","tool":"compare_amounts","args":{"a":"1.00","b":"2.00"}}'
    inv = Investigator(_DATASET, _REPORT,
                       provider=MockProvider([forever])).investigate(_target(), max_steps=3)
    assert inv.steps_used <= 3


def test_never_concluding_model_falls_back_without_dumping_json():
    """If the model uses its whole budget still asking for tools, it produced no
    finding — present the deterministic answer, never the raw JSON action."""
    forever = '{"action":"call_tool","tool":"compare_amounts","args":{"a":"1.00","b":"2.00"}}'
    inv = Investigator(_DATASET, _REPORT,
                       provider=MockProvider([forever])).investigate(_target(), max_steps=3)
    assert inv.finding_source == "deterministic"
    assert not inv.trusted
    assert inv.withheld_reason
    assert "call_tool" not in inv.presented_finding
    assert '"action"' not in inv.presented_finding


def test_audit_chain_valid_after_full_investigation():
    audit = AuditLog()
    inv = Investigator(_DATASET, _REPORT, provider=MockProvider(["Held for review."]),
                       audit=audit).investigate(_target())
    ok, reason = audit.verify()
    assert ok, f"audit chain broken: {reason}"
    actions = {e.action for e in audit.events}
    assert {"investigation_started", "tool_call", "llm_request",
            "llm_response", "investigation_finished"} <= actions
    assert inv.record_id


def test_queue_only_contains_records_the_engine_withheld():
    investigator = Investigator(_DATASET, _REPORT, provider=OfflineProvider("test"))
    results = investigator.investigate_queue(limit=5)
    assert results
    assert all(i.resolution != "auto_match" for i in results)
    # escalations are triaged first — they are the ones a human must arbitrate
    assert results[0].resolution in ("escalate", "exception")


def test_truncated_queue_is_a_representative_sample():
    """A --limit run should show different kinds of problem, not N of the same."""
    investigator = Investigator(_DATASET, _REPORT, provider=OfflineProvider("test"))
    anomalies = [i.anomaly for i in investigator.investigate_queue(limit=4)]
    assert len(set(anomalies)) == len(anomalies), f"sample not diverse: {anomalies}"


def test_queue_ordering_is_deterministic():
    inv_a = Investigator(_DATASET, _REPORT, provider=OfflineProvider("t"))
    inv_b = Investigator(_DATASET, _REPORT, provider=OfflineProvider("t"))
    first = [i.record_id for i in inv_a.investigate_queue(limit=8)]
    second = [i.record_id for i in inv_b.investigate_queue(limit=8)]
    assert first == second, "audit trails require a reproducible queue order"


def test_diverse_ordering_preserves_every_record():
    investigator = Investigator(_DATASET, _REPORT, provider=OfflineProvider("t"))
    expected = {r.record_id for r in _REPORT.results if r.resolution != "auto_match"}
    got = {i.record_id for i in investigator.investigate_queue()}
    assert got == expected, "reordering must not drop or duplicate work"


def test_deterministic_finding_does_not_repeat_itself():
    """A widened re-search must not restate the same sentence twice."""
    tid = _find("ambiguous_match", "bank_transaction") or _find("unknown_bank_credit",
                                                                "bank_transaction")
    if tid is None:
        return
    inv = Investigator(_DATASET, _REPORT, provider=OfflineProvider("t")).investigate(tid)
    sentences = [s.strip() for s in inv.presented_finding.split(". ") if s.strip()]
    assert len(sentences) == len(set(sentences)), inv.presented_finding


def test_investigation_is_json_serialisable():
    import json
    inv = Investigator(_DATASET, _REPORT, provider=OfflineProvider("t")).investigate(_target())
    blob = json.dumps(inv.as_dict())
    assert Decimal in (Decimal,) and len(blob) > 100


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok  {fn.__name__}")
    print(f"\nAll {len(fns)} agent tests passed.")
