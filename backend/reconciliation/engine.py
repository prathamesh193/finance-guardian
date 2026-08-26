"""The reconciliation engine — orchestrates matching + verification.

Pipeline per run:

    load  ->  payment checks (fee/tax, settled?)  ->  settlement<->bank match
          ->  arithmetic + refund + bank-amount verification
          ->  classify every record (anomaly, resolution, tier, confidence)

The engine emits one :class:`ReconciliationResult` per settlement, per bank
transaction and per payment — full coverage — so the Day-3 harness can score
each record type against ground truth. Crucially, **it makes zero LLM calls**:
this is the deterministic source of truth. The AI agent (Day 4) only ever reads
these results to investigate the exceptions the engine already surfaced.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from time import perf_counter

from backend.config import AUTO_MATCH_THRESHOLD, REVIEW_THRESHOLD
from backend.models import AnomalyType

from . import matcher, verifier
from .loader import Dataset, load_dataset
from .results import (
    ReconciliationReport,
    ReconciliationResult,
    RecordType,
    Resolution,
    Tier,
)

# Confidence anchors (0-100), calibrated to the matching signal strength.
_CONF_UTR_EXACT = 100.0        # bank reference matched exactly, on-date
_CONF_UTR_DATE_SHIFT = 97.0    # bank reference matched, credit posted a few days late
_CONF_AMOUNT_DATE_UTR = 92.0   # no UTR field, but the reference shows up in the narration
_CONF_AMOUNT_DATE_ONLY = 85.0  # recovered on amount+date alone
_CONF_MATCHED_DISCREPANT = 98.0  # certain it's the counterpart; the money just doesn't add up
_CONF_CERTAIN_EXCEPTION = 100.0  # fee/tax/missing/duplicate — provable with pure arithmetic
_CONF_NONE = 0.0
_NARRATION_CORROBORATION = 70.0  # narration/UTR similarity above this counts as corroboration


def _tier(resolution: str, confidence: float) -> str:
    """Route a decision to an operational lane (the 'bounded autonomy' policy)."""
    if resolution == Resolution.AUTO_MATCH.value:
        if confidence >= AUTO_MATCH_THRESHOLD:
            return Tier.AUTO_RESOLVE.value
        if confidence >= REVIEW_THRESHOLD:
            return Tier.AI_VERIFY.value
        return Tier.HUMAN_REVIEW.value
    if resolution == Resolution.ESCALATE.value:
        return Tier.UNRESOLVED.value
    return Tier.HUMAN_REVIEW.value  # every exception goes to a human


def reconcile(dataset: Dataset) -> ReconciliationReport:
    start = perf_counter()
    results: list[ReconciliationResult] = []

    settled_pids: set[str] = set()
    pid_to_settlement: dict[str, str] = {}
    for s in dataset.settlements:
        for pid in s.payment_ids:
            settled_pids.add(pid)
            pid_to_settlement[pid] = s.settlement_id

    order_to_pids: dict[str, list[str]] = {}
    for p in dataset.payments:
        order_to_pids.setdefault(p.order_id, []).append(p.payment_id)

    # ---- Settlement <-> bank matching (deterministic) ----------------------- #
    outcome = matcher.match_settlements(dataset.settlements, dataset.bank_transactions)

    # ---- Settlements -------------------------------------------------------- #
    for s in dataset.settlements:
        m = outcome.settlement_matches[s.settlement_id]
        arith = verifier.check_settlement_arithmetic(s)
        components = verifier.check_settlement_components(s, dataset.payment_by_id)
        refunds = verifier.check_settlement_refunds(s, dataset.refunds_by_payment)
        reasons: list[str] = []
        evidence: dict = {
            "net_amount": s.net_amount,
            "settlement_date": s.settlement_date.isoformat(),
        }

        if m.ambiguous:
            anomaly = AnomalyType.AMBIGUOUS_MATCH.value
            resolution = Resolution.ESCALATE.value
            confidence = max(10.0, 50.0 - 10.0 * (len(m.candidate_ids) - 1))
            reasons.append(
                f"{len(m.candidate_ids)} bank credits share this amount and date with no UTR — "
                "cannot prove which belongs here"
            )
            evidence["candidate_bank_ids"] = m.candidate_ids
        elif m.bank_id is None:
            anomaly = AnomalyType.MISSING_BANK_CREDIT.value
            resolution = Resolution.EXCEPTION.value
            confidence = _CONF_NONE
            reasons.append("no bank credit matches this settlement's amount, date or UTR")
        else:
            bank = dataset.bank_by_id[m.bank_id]
            bank_check = verifier.check_bank_amount(s, bank)
            evidence["bank_credit"] = bank.credit
            evidence["date_delta_days"] = m.date_delta_days
            if not bank_check.passed:
                anomaly = AnomalyType.AMOUNT_MISMATCH.value
                resolution = Resolution.EXCEPTION.value
                confidence = _CONF_MATCHED_DISCREPANT
                reasons.append(bank_check.detail)
                evidence["amount_delta"] = bank_check.delta
            elif not refunds.passed:
                anomaly = AnomalyType.REFUND_NOT_REFLECTED.value
                resolution = Resolution.EXCEPTION.value
                confidence = _CONF_MATCHED_DISCREPANT
                reasons.append(refunds.detail)
                evidence["refund_delta"] = refunds.delta
            elif not arith.passed:
                anomaly = AnomalyType.AMOUNT_MISMATCH.value
                resolution = Resolution.EXCEPTION.value
                confidence = _CONF_MATCHED_DISCREPANT
                reasons.append(arith.detail)
            elif not components.passed:
                anomaly = AnomalyType.AMOUNT_MISMATCH.value
                resolution = Resolution.EXCEPTION.value
                confidence = _CONF_MATCHED_DISCREPANT
                reasons.append(components.detail)
            else:
                # Clean reconciliation — classify by how strong the match was.
                resolution = Resolution.AUTO_MATCH.value
                if m.method == "utr" and (m.date_delta_days or 0) == 0:
                    anomaly = AnomalyType.CLEAN.value
                    confidence = _CONF_UTR_EXACT
                    reasons.append(f"UTR {s.utr} matches the bank credit exactly")
                elif m.method == "utr":
                    anomaly = AnomalyType.DATE_SHIFT.value
                    confidence = _CONF_UTR_DATE_SHIFT
                    reasons.append(
                        f"UTR matches; bank credit posted {m.date_delta_days} day(s) after settlement"
                    )
                elif m.narration_ratio >= _NARRATION_CORROBORATION:
                    anomaly = AnomalyType.UTR_GARBLED.value
                    confidence = _CONF_AMOUNT_DATE_UTR
                    reasons.append(
                        f"amount and date match; UTR recovered from narration "
                        f"(similarity {m.narration_ratio:.0f}%)"
                    )
                    evidence["narration_ratio"] = round(m.narration_ratio, 1)
                else:
                    anomaly = AnomalyType.CLEAN.value
                    confidence = _CONF_AMOUNT_DATE_ONLY
                    reasons.append("amount and date match a single bank credit")

        results.append(
            ReconciliationResult(
                record_type=RecordType.SETTLEMENT.value,
                record_id=s.settlement_id,
                anomaly=anomaly,
                resolution=resolution,
                tier=_tier(resolution, confidence),
                confidence=confidence,
                matched_id=m.bank_id,
                amount=s.net_amount,
                reasons=reasons,
                evidence=evidence,
            )
        )

    # ---- Bank transactions -------------------------------------------------- #
    for b in dataset.bank_transactions:
        reasons = []
        evidence = {"credit": b.credit, "txn_date": b.txn_date.isoformat()}
        if b.transaction_id in outcome.unknown_bank_ids:
            anomaly = AnomalyType.UNKNOWN_BANK_CREDIT.value
            resolution = Resolution.EXCEPTION.value
            confidence = _CONF_NONE
            matched_id = None
            reasons.append("bank credit with no settlement behind it")
        elif b.transaction_id in outcome.ambiguous_bank_ids:
            anomaly = AnomalyType.AMBIGUOUS_MATCH.value
            resolution = Resolution.ESCALATE.value
            confidence = 40.0
            matched_id = None
            reasons.append("shares amount and date with another credit and has no UTR")
        else:
            sid = outcome.bank_to_settlement.get(b.transaction_id)
            matched_id = sid
            s = dataset.settlement_by_id.get(sid) if sid else None
            m = outcome.settlement_matches.get(sid) if sid else None
            bank_check = verifier.check_bank_amount(s, b) if s else None
            if s is None or m is None:
                anomaly = AnomalyType.UNKNOWN_BANK_CREDIT.value
                resolution = Resolution.EXCEPTION.value
                confidence = _CONF_NONE
                reasons.append("bank credit with no settlement behind it")
            elif bank_check is not None and not bank_check.passed:
                anomaly = AnomalyType.AMOUNT_MISMATCH.value
                resolution = Resolution.EXCEPTION.value
                confidence = _CONF_MATCHED_DISCREPANT
                reasons.append(bank_check.detail)
            elif m.method == "utr" and (m.date_delta_days or 0) == 0:
                anomaly = AnomalyType.CLEAN.value
                resolution = Resolution.AUTO_MATCH.value
                confidence = _CONF_UTR_EXACT
                reasons.append(f"matched to settlement {sid} by UTR")
            elif m.method == "utr":
                anomaly = AnomalyType.DATE_SHIFT.value
                resolution = Resolution.AUTO_MATCH.value
                confidence = _CONF_UTR_DATE_SHIFT
                reasons.append(f"matched to settlement {sid} by UTR; posted {m.date_delta_days} day(s) late")
            elif m.narration_ratio >= _NARRATION_CORROBORATION:
                anomaly = AnomalyType.UTR_GARBLED.value
                resolution = Resolution.AUTO_MATCH.value
                confidence = _CONF_AMOUNT_DATE_UTR
                reasons.append(f"matched to settlement {sid} by amount+date; UTR recovered from narration")
            else:
                anomaly = AnomalyType.CLEAN.value
                resolution = Resolution.AUTO_MATCH.value
                confidence = _CONF_AMOUNT_DATE_ONLY
                reasons.append(f"matched to settlement {sid} by amount+date")

        results.append(
            ReconciliationResult(
                record_type=RecordType.BANK_TRANSACTION.value,
                record_id=b.transaction_id,
                anomaly=anomaly,
                resolution=resolution,
                tier=_tier(resolution, confidence),
                confidence=confidence,
                matched_id=matched_id,
                amount=b.credit,
                reasons=reasons,
                evidence=evidence,
            )
        )

    # ---- Payments ----------------------------------------------------------- #
    for p in dataset.payments:
        fee_check = verifier.check_payment_fee(p)
        tax_check = verifier.check_payment_tax(p)
        reasons = []
        evidence = {"amount": p.amount, "method": p.method}
        matched_id = pid_to_settlement.get(p.payment_id)

        if not fee_check.passed:
            anomaly = AnomalyType.FEE_DISCREPANCY.value
            resolution = Resolution.EXCEPTION.value
            confidence = _CONF_CERTAIN_EXCEPTION
            reasons.append(fee_check.detail)
            evidence["fee_delta"] = fee_check.delta
        elif not tax_check.passed:
            anomaly = AnomalyType.TAX_DISCREPANCY.value
            resolution = Resolution.EXCEPTION.value
            confidence = _CONF_CERTAIN_EXCEPTION
            reasons.append(tax_check.detail)
            evidence["tax_delta"] = tax_check.delta
        elif p.payment_id not in settled_pids:
            others = [q for q in order_to_pids.get(p.order_id, []) if q != p.payment_id]
            if others:
                anomaly = AnomalyType.DUPLICATE_PAYMENT.value
                resolution = Resolution.EXCEPTION.value
                confidence = _CONF_CERTAIN_EXCEPTION
                reasons.append(f"same order ({p.order_id}) already charged on payment {others[0]}")
                evidence["duplicate_of"] = others[0]
            else:
                anomaly = AnomalyType.MISSING_SETTLEMENT.value
                resolution = Resolution.EXCEPTION.value
                confidence = _CONF_CERTAIN_EXCEPTION
                reasons.append("payment captured but never appears in any settlement")
        else:
            anomaly = AnomalyType.CLEAN.value
            resolution = Resolution.AUTO_MATCH.value
            confidence = _CONF_UTR_EXACT
            reasons.append(f"fee/tax correct; settled in {matched_id}")

        results.append(
            ReconciliationResult(
                record_type=RecordType.PAYMENT.value,
                record_id=p.payment_id,
                anomaly=anomaly,
                resolution=resolution,
                tier=_tier(resolution, confidence),
                confidence=confidence,
                matched_id=matched_id,
                amount=p.amount,
                reasons=reasons,
                evidence=evidence,
            )
        )

    duration = perf_counter() - start
    return ReconciliationReport(
        results=results,
        generated_at=datetime.now(),
        duration_seconds=duration,
        dataset_counts=dataset.counts,
    )


def reconcile_dir(data_dir: Path | None = None) -> ReconciliationReport:
    """Convenience: load a dataset from disk and reconcile it."""
    return reconcile(load_dataset(data_dir))
