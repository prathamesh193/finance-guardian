"""The investigation agent: bounded autonomy over the exception tail.

How a single investigation runs:

1. **Deterministic evidence first.** Before the model is consulted at all, an
   evidence plan chosen from the record's anomaly type runs against the tools. So
   the agent never reasons from a blank slate, and an investigation still produces
   something useful when there is no LLM available.
2. **A bounded tool-calling loop.** The model may then request further tools, one
   per turn, up to ``max_steps``. It replies in JSON — either a tool request or a
   final finding. It cannot loop forever, cannot call anything outside the
   registry, and cannot mutate data.
3. **Verification before presentation.** The finding is checked claim-by-claim
   against the facts the tools actually produced. Only a fully traceable finding
   is presented as authoritative; anything unsupported or contradicted is withheld
   and replaced by the deterministic explanation, with the reason recorded.
4. **Everything is audited.** Prompt, response, each tool call, and the
   verification verdict all land in the hash-chained log.

The result is an agent whose *usefulness* depends on the LLM but whose
*correctness* does not.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

from backend.reconciliation.loader import Dataset
from backend.reconciliation.results import RecordType

from .audit import AuditLog
from .provider import (
    LLMProvider,
    LLMResponse,
    OfflineProvider,
    describe_provider,
    get_provider,
)
from .tools import InvestigationTools, tool_catalogue
from .verification import VerificationReport, dataset_identifiers, verify_finding

SYSTEM_PROMPT = """You are a finance controller's investigation assistant.

Absolute rules:
1. You do NOT perform arithmetic. If you need a difference, call compare_amounts.
   Any figure you state must have come from a tool result verbatim.
2. You do NOT decide whether a record is reconciled. The deterministic engine has
   already decided. Your job is to EXPLAIN why, using evidence.
3. You never invent record identifiers. Only cite ids that appear in tool results.
4. If the evidence is insufficient to explain the discrepancy, say so plainly and
   recommend what a human should check. That is a valid and useful answer.

Every claim you make will be automatically checked against the computed data. An
unverifiable figure causes your entire finding to be discarded, so cite tool
output exactly."""

_RESPONSE_CONTRACT = """Reply with a single JSON object and nothing else.

To gather more evidence:
  {"action": "call_tool", "tool": "<tool_name>", "args": {...}, "why": "<short reason>"}

To finish:
  {"action": "final", "finding": "<2-5 sentences: what happened, the evidence, and what the human should do>"}"""

_FINAL_CONTRACT = """This is your FINAL turn — no more tools are available. Conclude
now from the evidence already gathered above. Do NOT request another tool.

Reply with a single JSON object and nothing else:
  {"action": "final", "finding": "<2-5 sentences: what happened, the evidence, and what the human should do>"}"""


@dataclass
class ToolCallRecord:
    tool: str
    args: dict
    result: dict
    requested_by: str = "plan"      # "plan" (deterministic) or "model"
    why: str = ""

    def as_dict(self) -> dict:
        return {"tool": self.tool, "args": self.args, "requested_by": self.requested_by,
                "why": self.why, "result": self.result}


@dataclass
class Investigation:
    record_id: str
    record_type: str = ""
    anomaly: str = ""
    resolution: str = ""
    confidence: float = 0.0
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    llm_finding: str = ""
    presented_finding: str = ""
    finding_source: str = "deterministic"   # "model" | "deterministic"
    verification: VerificationReport | None = None
    used_llm: bool = False
    withheld_reason: str | None = None
    provider: str = ""
    model: str = ""
    steps_used: int = 0
    duration_seconds: float = 0.0

    @property
    def trusted(self) -> bool:
        """True only when a *model-authored* finding passed verification.

        Deliberately not "the presented text verified": the deterministic
        fallback always verifies (it is built from tool output), so conflating
        the two would let a withheld hallucination serialise as ``verified``.
        """
        return (self.finding_source == "model"
                and bool(self.verification and self.verification.trustworthy))

    def as_dict(self) -> dict:
        return {
            "record_id": self.record_id,
            "record_type": self.record_type,
            "anomaly": self.anomaly,
            "resolution": self.resolution,
            "confidence": self.confidence,
            "provider": self.provider,
            "model": self.model,
            "used_llm": self.used_llm,
            "steps_used": self.steps_used,
            "tool_calls": [t.as_dict() for t in self.tool_calls],
            "llm_finding": self.llm_finding,
            "presented_finding": self.presented_finding,
            "finding_source": self.finding_source,
            "trusted": self.trusted,
            "withheld_reason": self.withheld_reason,
            "verification": self.verification.as_dict() if self.verification else None,
            "duration_seconds": round(self.duration_seconds, 3),
        }


# --------------------------------------------------------------------------- #
# Evidence plans: what to gather before asking the model anything
# --------------------------------------------------------------------------- #
def evidence_plan(record_type: str, anomaly: str, record_id: str, utr: str | None,
                  order_id: str | None = None) -> list[tuple[str, dict]]:
    """Deterministic first moves, keyed on what the engine already found.

    This runs before the model is consulted, so every investigation starts from
    real evidence rather than a blank slate — and an investigation with no LLM at
    all still has facts to describe.
    """
    plan: list[tuple[str, dict]] = [("get_engine_verdict", {"record_id": record_id})]
    S = {"settlement_id": record_id}
    P = {"payment_id": record_id}

    if record_type == RecordType.SETTLEMENT.value:
        plan.append(("get_settlement", S))
        if anomaly in ("amount_mismatch", "missing_bank_credit", "ambiguous_match"):
            plan.append(("find_candidate_bank_credits", S))
            if anomaly == "missing_bank_credit" and utr:
                plan.append(("search_bank_narrations", {"query": utr}))
        if anomaly in ("amount_mismatch", "fee_discrepancy", "tax_discrepancy"):
            plan.append(("recompute_settlement", S))
            plan.append(("list_component_payments", {"settlement_id": record_id, "limit": 5}))
        if anomaly == "refund_not_reflected":
            plan.append(("list_refunds_for_settlement", S))
            plan.append(("recompute_settlement", S))

    elif record_type == RecordType.BANK_TRANSACTION.value:
        plan.append(("get_bank_transaction", {"transaction_id": record_id}))
        # A flagged bank line is only explicable by reference to the settlements
        # that might have produced it.
        plan.append(("find_candidate_settlements", {"transaction_id": record_id}))
        if anomaly == "unknown_bank_credit":
            # the narrow search finds nothing by definition here, so widen once to
            # give a human a lead rather than a dead end
            plan.append(("find_candidate_settlements",
                         {"transaction_id": record_id,
                          "amount_tolerance": "5000.00", "date_window": 10}))

    elif record_type == RecordType.PAYMENT.value:
        plan.append(("get_payment", P))
        if anomaly in ("fee_discrepancy", "tax_discrepancy"):
            plan.append(("recompute_payment_charges", P))
        if anomaly == "duplicate_payment" and order_id:
            plan.append(("find_payments_for_order", {"order_id": order_id}))
        if anomaly == "missing_settlement":
            plan.append(("find_settlements_for_payment", P))
    return plan


class Investigator:
    """Runs investigations over a reconciled dataset."""

    def __init__(self, dataset: Dataset, report, provider: LLMProvider | None = None,
                 audit: AuditLog | None = None):
        self.dataset = dataset
        self.report = report
        # `is not None`, not `or`: an empty AuditLog is falsy (it defines __len__),
        # so `audit or AuditLog()` would silently discard the caller's log.
        self.audit = audit if audit is not None else AuditLog()
        self.provider = provider or get_provider()
        self.tools = InvestigationTools(dataset, report, self.audit)
        self._by_record = {r.record_id: r for r in report.results}
        self._ids = dataset_identifiers(dataset)

    # ------------------------------------------------------------------ main #
    def investigate(self, record_id: str, max_steps: int = 3) -> Investigation:
        started = time.perf_counter()
        result = self._by_record.get(record_id)
        inv = Investigation(record_id=record_id, provider=self.provider.name,
                            model=getattr(self.provider, "model", ""))
        if result is None:
            inv.presented_finding = f"No reconciliation result exists for '{record_id}'."
            inv.withheld_reason = "unknown record"
            return inv

        inv.record_type = result.record_type
        inv.anomaly = result.anomaly
        inv.resolution = result.resolution
        inv.confidence = result.confidence

        self.audit.append("agent", "investigation_started", record_id,
                          anomaly=result.anomaly, resolution=result.resolution,
                          provider=self.provider.name)

        # 1. deterministic evidence
        utr = order_id = None
        if result.record_type == RecordType.SETTLEMENT.value:
            s = self.dataset.settlement_by_id.get(record_id)
            utr = s.utr if s else None
        elif result.record_type == RecordType.PAYMENT.value:
            p = self.dataset.payment_by_id.get(record_id)
            order_id = p.order_id if p else None
        for tool, args in evidence_plan(result.record_type, result.anomaly, record_id,
                                        utr, order_id):
            inv.tool_calls.append(ToolCallRecord(tool, args, self.tools.call(tool, args), "plan"))

        # 2. optional LLM loop
        if not isinstance(self.provider, OfflineProvider):
            inv.used_llm = True
            self._run_llm_loop(inv, max_steps)
        else:
            inv.withheld_reason = f"offline mode: {getattr(self.provider, 'reason', 'no LLM')}"

        # 3. verify and decide what to present
        self._finalise(inv)
        inv.duration_seconds = time.perf_counter() - started
        self.audit.append("agent", "investigation_finished", record_id,
                          used_llm=inv.used_llm, trusted=inv.trusted,
                          verdict=inv.verification.verdict if inv.verification else "n/a")
        return inv

    # -------------------------------------------------------------- llm loop #
    def _run_llm_loop(self, inv: Investigation, max_steps: int) -> None:
        for step in range(1, max_steps + 1):
            inv.steps_used = step
            final_turn = step == max_steps
            prompt = self._build_prompt(inv, final_turn=final_turn)
            self.audit.append("agent", "llm_request", inv.record_id,
                              step=step, prompt_chars=len(prompt))
            response: LLMResponse = self.provider.complete(prompt, system=SYSTEM_PROMPT)
            self.audit.append("agent", "llm_response", inv.record_id,
                              step=step, **response.as_dict())

            if not response.ok:
                inv.withheld_reason = f"LLM unavailable: {response.error}"
                return

            action = _parse_action(response.text)
            # Tool requests are only honoured before the final turn. The last turn
            # is reserved for a conclusion (the prompt says so), so the model can
            # never burn its whole budget on tool calls and leave nothing to show.
            if action.get("action") == "call_tool" and not final_turn:
                tool = str(action.get("tool", ""))
                args = action.get("args") or {}
                if not isinstance(args, dict):
                    args = {}
                inv.tool_calls.append(ToolCallRecord(
                    tool, args, self.tools.call(tool, args), "model",
                    str(action.get("why", ""))[:200]))
                continue

            # A `final` action gives us its finding; anything else on the last turn
            # (e.g. the model still asked for a tool) has no prose to trust, so we
            # deliberately do NOT fall back to response.text — the raw JSON action
            # is not a finding. Empty -> deterministic fallback downstream.
            if action.get("action") == "call_tool":
                inv.withheld_reason = ("model kept requesting tools and did not "
                                       "conclude within the step budget")
                return
            inv.llm_finding = str(action.get("finding") or response.text or "").strip()
            return

    def _build_prompt(self, inv: Investigation, final_turn: bool = False) -> str:
        evidence = json.dumps([t.as_dict() for t in inv.tool_calls], indent=2)[:12000]
        contract = _FINAL_CONTRACT if final_turn else _RESPONSE_CONTRACT
        return f"""A reconciliation record has been flagged. Explain it.

RECORD
  id:         {inv.record_id}
  type:       {inv.record_type}
  engine found: {inv.anomaly}
  engine decision: {inv.resolution} (confidence {inv.confidence})

EVIDENCE ALREADY GATHERED (tool results — cite figures from here verbatim)
{evidence}

TOOLS YOU MAY CALL
{tool_catalogue()}

{contract}"""

    # -------------------------------------------------------------- finalise #
    def _finalise(self, inv: Investigation) -> None:
        tool_results = [t.result for t in inv.tool_calls]
        deterministic = self._deterministic_finding(inv)

        if not inv.llm_finding:
            inv.presented_finding = deterministic
            inv.finding_source = "deterministic"
            inv.verification = verify_finding(deterministic, tool_results, self._ids,
                                              inv.resolution)
            if not inv.withheld_reason:
                inv.withheld_reason = "model produced no finding"
            return

        report = verify_finding(inv.llm_finding, tool_results, self._ids, inv.resolution)
        inv.verification = report
        self.audit.append("verifier", "claims_verified", inv.record_id, **report.as_dict())

        if report.trustworthy:
            inv.presented_finding = inv.llm_finding
            inv.finding_source = "model"
        else:
            inv.presented_finding = deterministic
            inv.finding_source = "deterministic"
            inv.withheld_reason = report.summary_line()

    def _deterministic_finding(self, inv: Investigation) -> str:
        """Plain-language explanation built only from engine output and tool facts.

        This is the floor on quality: no LLM, no network, still a real answer.
        """
        result = self._by_record.get(inv.record_id)
        reasons = list(result.reasons) if result else []
        lines = [
            f"{inv.record_type.replace('_', ' ').title()} {inv.record_id} was classified as "
            f"'{inv.anomaly}' and routed to '{inv.resolution}' "
            f"(confidence {inv.confidence:.0f})."
        ]
        if reasons:
            lines.append("Evidence: " + " ".join(r.rstrip(".") + "." for r in reasons))

        for call in inv.tool_calls:
            r = call.result
            if not isinstance(r, dict) or "error" in r:
                continue
            if call.tool == "find_candidate_bank_credits":
                lines.append(f"Bank search: {r.get('candidate_count', 0)} candidate credit(s) "
                             f"within tolerance — {r.get('interpretation', '')}.")
            elif call.tool == "find_candidate_settlements":
                lines.append(f"Settlement search: {r.get('candidate_count', 0)} candidate "
                             f"settlement(s) — {r.get('interpretation', '')}.")
            elif call.tool == "recompute_settlement" and not r.get("all_checks_passed", True):
                failed = [c["name"] for c in r.get("checks", []) if not c.get("passed")]
                lines.append("Recomputation from component payments failed: "
                             + ", ".join(failed) + f"; net differs by {r.get('net_delta')}.")
            elif call.tool == "recompute_payment_charges" and not r.get("all_checks_passed", True):
                lines.append(f"At the contracted {r.get('method')} rate of "
                             f"{r.get('contracted_fee_rate')}, fee should be "
                             f"{r.get('fee_expected')} and GST {r.get('tax_expected')}; "
                             f"recorded were {r.get('fee_recorded')} and "
                             f"{r.get('tax_recorded')}.")
            elif call.tool == "find_payments_for_order":
                lines.append(f"Order {r.get('order_id')} carries {r.get('payment_count')} "
                             f"payment(s) totalling {r.get('total_charged')} — "
                             f"{r.get('interpretation', '')}.")
            elif call.tool == "find_settlements_for_payment":
                lines.append(f"Settlement lookup: due {r.get('expected_settlement_date')}, "
                             f"{r.get('interpretation', '')}.")
            elif call.tool == "list_refunds_for_settlement" and not r.get("matches", True):
                lines.append(f"Refund ledger shows {r.get('refund_total_from_ledger')} but the "
                             f"settlement deducted {r.get('refund_amount_deducted_by_settlement')} "
                             f"(difference {r.get('delta')}).")

        lines.append(_recommendation(inv.anomaly))
        # A widened re-search can restate an identical conclusion; say it once.
        deduped = list(dict.fromkeys(lines))
        return " ".join(deduped)

    # ---------------------------------------------------------------- queues #
    def investigate_queue(self, limit: int | None = None, max_steps: int = 3,
                          diverse: bool = True) -> list[Investigation]:
        """Investigate the records the engine refused to auto-resolve.

        With ``diverse`` (the default) the queue is round-robined across anomaly
        types, so a truncated run (``limit=5``) returns five *different kinds* of
        problem instead of five copies of the most common one. Ordering stays
        fully deterministic — same dataset, same sequence, every time.
        """
        queue = [r for r in self.report.results if r.resolution != "auto_match"]
        queue.sort(key=lambda r: (r.resolution != "escalate", r.anomaly, r.record_id))
        if diverse:
            queue = _round_robin_by_anomaly(queue)
        if limit is not None:
            queue = queue[:limit]
        return [self.investigate(r.record_id, max_steps=max_steps) for r in queue]


def _round_robin_by_anomaly(queue: list) -> list:
    """Interleave records so consecutive items differ in anomaly type."""
    buckets: dict[str, list] = {}
    for r in queue:                      # dicts keep insertion order, so the
        buckets.setdefault(r.anomaly, []).append(r)   # incoming sort is preserved
    ordered: list = []
    while any(buckets.values()):
        for key in list(buckets):
            if buckets[key]:
                ordered.append(buckets[key].pop(0))
    return ordered


_RECOMMENDATIONS = {
    "amount_mismatch": "Recommended action: confirm with the bank whether a deduction at source "
                       "or a partial payout explains the gap before adjusting the ledger.",
    "missing_bank_credit": "Recommended action: check whether the payout is still in transit, "
                           "then raise it with the bank quoting the settlement UTR.",
    "ambiguous_match": "Recommended action: a human must pick the correct credit — two or more "
                       "candidates are equally consistent with the evidence.",
    "fee_discrepancy": "Recommended action: verify the contracted fee rate for this method; the "
                       "charged fee does not match the configured rate.",
    "tax_discrepancy": "Recommended action: re-derive GST on the corrected fee and reconcile the "
                       "tax ledger.",
    "refund_not_reflected": "Recommended action: confirm whether the refund settles in a later "
                            "cycle; if not, the settlement is overstated.",
    "duplicate_payment": "Recommended action: confirm the duplicate capture with the customer "
                         "record and refund if genuinely charged twice.",
    "missing_settlement": "Recommended action: check whether the payment falls in a later "
                          "settlement cycle or was held for risk review.",
    "unknown_bank_credit": "Recommended action: identify the source of this credit — it has no "
                           "settlement behind it and may belong to another account or product.",
}


def _recommendation(anomaly: str) -> str:
    return _RECOMMENDATIONS.get(
        anomaly, "Recommended action: review manually — the evidence does not identify a cause.")


def _parse_action(text: str) -> dict:
    """Pull the first JSON object out of a model reply, tolerantly."""
    if not text:
        return {}
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    # not JSON — treat the whole reply as a final answer
    return {"action": "final", "finding": text.strip()}


def build_investigator(data_dir=None, provider: LLMProvider | None = None) -> Investigator:
    """Convenience: load data, reconcile, and return a ready investigator."""
    from backend.reconciliation import reconcile
    from backend.reconciliation.loader import load_dataset

    dataset = load_dataset(data_dir)
    return Investigator(dataset, reconcile(dataset), provider=provider)


__all__ = [
    "Investigator", "Investigation", "ToolCallRecord", "evidence_plan",
    "build_investigator", "describe_provider", "SYSTEM_PROMPT",
]
