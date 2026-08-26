"""Evaluation harness: measure the engine against ground truth.

Beyond a single accuracy number, this harness answers the questions a reviewer
would actually ask:

* Per record type — is the headline number carried by the *hard* cases
  (settlement↔bank matching) or diluted by the easy ones (payment arithmetic)?
* Per anomaly class — which specific failure modes does it catch, and which
  does it confuse?
* Safety — did it ever auto-approve something that needed a human? (the only
  error that truly matters in finance)
* Robustness — does it hold across many seeds, or is it tuned to one dataset?
* Scale — what is the throughput as the batch grows?
* Sensitivity — are the matching tolerances principled, and *how* does the
  system fail when they're wrong? (safely, or silently?)

Everything here is deterministic and LLM-free.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal

from backend.data_generation.generator import DEFAULT_ANOMALIES, generate_dataset
from backend.models import AnomalyType, ExpectedResolution
from backend.reconciliation import matcher, reconcile, verifier
from backend.reconciliation.loader import Dataset
from backend.reconciliation.results import RecordType

from .metrics import (
    ClassificationReport,
    SafetyMetrics,
    classification_report,
    safety_metrics,
)

# ground-truth section name for each record type
_SECTION = {
    RecordType.SETTLEMENT.value: "settlements",
    RecordType.BANK_TRANSACTION.value: "bank_transactions",
    RecordType.PAYMENT.value: "payments",
}

RESOLUTION_LABELS = [e.value for e in ExpectedResolution]
ANOMALY_LABELS = [e.value for e in AnomalyType]


@dataclass
class EvaluationResult:
    """Full evaluation of one reconciliation run."""

    resolution: ClassificationReport
    anomaly: ClassificationReport
    safety: SafetyMetrics
    per_type_resolution: dict[str, ClassificationReport] = field(default_factory=dict)
    per_type_anomaly: dict[str, ClassificationReport] = field(default_factory=dict)
    counts: dict = field(default_factory=dict)
    duration_seconds: float = 0.0
    records: int = 0

    @property
    def throughput(self) -> float:
        return (self.records / self.duration_seconds) if self.duration_seconds else 0.0

    def as_dict(self) -> dict:
        return {
            "records": self.records,
            "duration_seconds": round(self.duration_seconds, 4),
            "throughput_per_sec": round(self.throughput, 1),
            "dataset_counts": self.counts,
            "resolution": self.resolution.as_dict(),
            "anomaly": self.anomaly.as_dict(),
            "safety": self.safety.as_dict(),
            "per_type_resolution": {
                k: {
                    "accuracy": round(v.accuracy, 4),
                    "total": v.total,
                    "correct": v.correct,
                }
                for k, v in self.per_type_resolution.items()
            },
            "per_type_anomaly": {
                k: {
                    "accuracy": round(v.accuracy, 4),
                    "total": v.total,
                    "correct": v.correct,
                    "macro_f1": v.macro_f1,
                }
                for k, v in self.per_type_anomaly.items()
            },
        }


def aligned_pairs(dataset: Dataset, report, field_name: str, record_type: str | None = None):
    """Zip engine decisions with ground-truth labels into (truth, prediction).

    ``field_name`` is ``"resolution"`` or ``"anomaly"``. Records without a
    ground-truth entry would silently vanish from the metrics, so we raise
    instead — a missing label means the dataset and the run are out of sync.
    """
    gt = dataset.ground_truth
    if not gt:
        raise ValueError("dataset has no ground truth; load with with_ground_truth=True")

    key = "expected_resolution" if field_name == "resolution" else "anomaly_type"
    pairs: list[tuple[str, str]] = []
    for r in report.results:
        if record_type is not None and r.record_type != record_type:
            continue
        rec = gt[_SECTION[r.record_type]].get(r.record_id)
        if rec is None:
            raise KeyError(f"no ground truth for {r.record_type} {r.record_id}")
        pairs.append((rec[key], getattr(r, field_name)))
    return pairs


def evaluate(dataset: Dataset) -> EvaluationResult:
    """Reconcile a dataset and score every decision against ground truth."""
    report = reconcile(dataset)

    res_pairs = aligned_pairs(dataset, report, "resolution")
    anom_pairs = aligned_pairs(dataset, report, "anomaly")

    per_type_res, per_type_anom = {}, {}
    for rt in RecordType:
        rp = aligned_pairs(dataset, report, "resolution", rt.value)
        ap = aligned_pairs(dataset, report, "anomaly", rt.value)
        if rp:
            per_type_res[rt.value] = classification_report(rp, RESOLUTION_LABELS)
            per_type_anom[rt.value] = classification_report(ap, ANOMALY_LABELS)

    return EvaluationResult(
        resolution=classification_report(res_pairs, RESOLUTION_LABELS),
        anomaly=classification_report(anom_pairs, ANOMALY_LABELS),
        safety=safety_metrics(res_pairs, safe_label=ExpectedResolution.AUTO_MATCH.value),
        per_type_resolution=per_type_res,
        per_type_anomaly=per_type_anom,
        counts=dataset.counts,
        duration_seconds=report.duration_seconds,
        records=len(report.results),
    )


def build_dataset(n_payments=1000, seed=42, days=60, anomalies=None) -> Dataset:
    """Generate a labelled dataset in memory (no disk round-trip)."""
    d = generate_dataset(n_payments=n_payments, seed=seed, days=days, anomalies=anomalies)
    return Dataset(d["payments"], d["refunds"], d["settlements"],
                   d["bank_transactions"], ground_truth=d["ground_truth"])


def evaluate_seed(seed: int, n_payments=1000, days=60, anomalies=None) -> EvaluationResult:
    return evaluate(build_dataset(n_payments, seed, days, anomalies))


# --------------------------------------------------------------------------- #
# Robustness across seeds
# --------------------------------------------------------------------------- #
@dataclass
class SeedSweep:
    seeds: list[int]
    results: list[EvaluationResult]

    def _vals(self, fn) -> list[float]:
        return [fn(r) for r in self.results]

    def summary(self) -> dict:
        res_acc = self._vals(lambda r: r.resolution.accuracy)
        anom_acc = self._vals(lambda r: r.anomaly.accuracy)
        crit = self._vals(lambda r: r.safety.critical_errors)
        settle_acc = self._vals(
            lambda r: r.per_type_resolution[RecordType.SETTLEMENT.value].accuracy
        )
        return {
            "seeds": self.seeds,
            "runs": len(self.results),
            "resolution_accuracy": _stat(res_acc),
            "anomaly_accuracy": _stat(anom_acc),
            "settlement_resolution_accuracy": _stat(settle_acc),
            "critical_errors_total": int(sum(crit)),
            "critical_errors_max": int(max(crit)) if crit else 0,
        }


def sweep_seeds(seeds: list[int], n_payments=1000, days=60) -> SeedSweep:
    return SeedSweep(seeds=list(seeds),
                     results=[evaluate_seed(s, n_payments, days) for s in seeds])


# --------------------------------------------------------------------------- #
# Throughput at scale
# --------------------------------------------------------------------------- #
def throughput_benchmark(sizes: list[int], seed=42, days=60) -> list[dict]:
    """Measure engine throughput as the batch grows.

    ``days`` scales with size so settlement batches stay realistically sized
    rather than becoming a few enormous buckets.
    """
    rows = []
    for n in sizes:
        scaled_days = max(days, n // 20)
        r = evaluate_seed(seed, n_payments=n, days=scaled_days)
        rows.append({
            "payments_requested": n,
            "records_processed": r.records,
            "settlements": r.counts["settlements"],
            "duration_seconds": round(r.duration_seconds, 4),
            "throughput_per_sec": round(r.throughput, 1),
            "resolution_accuracy": round(r.resolution.accuracy, 4),
            "critical_errors": r.safety.critical_errors,
        })
    return rows


# --------------------------------------------------------------------------- #
# Stress test: heavy anomaly density
# --------------------------------------------------------------------------- #
STRESS_ANOMALIES = {
    "utr_garbled": 30,
    "date_shift": 25,
    "amount_mismatch": 30,
    "missing_bank_credit": 15,
    "refund_not_reflected": 15,
    "ambiguous_pairs": 10,       # 10 pairs = 20 settlements + 20 credits
    "unknown_bank_credit": 40,
    "missing_settlement": 80,
    "duplicate_payment": 70,
    "fee_discrepancy": 80,
    "tax_discrepancy": 70,
}


def stress_test(seed=2026, n_payments=3000, days=180) -> EvaluationResult:
    """A deliberately hostile dataset: most settlements carry a defect.

    The default mix is realistic (a few percent anomalous). This inverts that to
    find the breaking point — and, importantly, to check *how* it breaks: does
    it start silently auto-approving broken records, or does it degrade into
    honest escalations?
    """
    return evaluate_seed(seed, n_payments=n_payments, days=days, anomalies=STRESS_ANOMALIES)


# --------------------------------------------------------------------------- #
# Tolerance sensitivity
# --------------------------------------------------------------------------- #
@contextmanager
def _patched_tolerances(amount: Decimal | None = None, date_days: int | None = None):
    """Temporarily override the matching tolerances.

    The engine reads these as module globals in ``matcher`` and ``verifier``, so
    we patch both and restore afterwards. Used only by the sensitivity analysis.
    """
    saved = (matcher.AMOUNT_TOLERANCE, matcher.DATE_TOLERANCE_DAYS, verifier.AMOUNT_TOLERANCE)
    try:
        if amount is not None:
            matcher.AMOUNT_TOLERANCE = amount
            verifier.AMOUNT_TOLERANCE = amount
        if date_days is not None:
            matcher.DATE_TOLERANCE_DAYS = date_days
        yield
    finally:
        matcher.AMOUNT_TOLERANCE, matcher.DATE_TOLERANCE_DAYS, verifier.AMOUNT_TOLERANCE = saved


def amount_tolerance_sweep(values: list[str], seed=42, n_payments=1000) -> list[dict]:
    """Show what a wrong amount tolerance costs.

    The generator injects amount discrepancies of roughly Rs 500-5,000. As the
    tolerance approaches that range, genuine mismatches get absorbed as
    "close enough" and the engine starts signing off on broken settlements —
    i.e. **critical errors**. This is the empirical justification for the
    Rs 1.00 default.
    """
    dataset = build_dataset(n_payments, seed)
    rows = []
    for v in values:
        with _patched_tolerances(amount=Decimal(v)):
            r = evaluate(dataset)
        rows.append({
            "amount_tolerance": v,
            "resolution_accuracy": round(r.resolution.accuracy, 4),
            "critical_errors": r.safety.critical_errors,
            "critical_error_rate": round(r.safety.critical_error_rate, 4),
            "false_alarms": r.safety.false_alarms,
            "auto_match_precision": (
                round(r.safety.auto_match_precision, 4)
                if r.safety.auto_match_precision is not None else None
            ),
        })
    return rows


def date_tolerance_sweep(values: list[int], seed=42, n_payments=1000) -> list[dict]:
    """Show what a wrong date window costs.

    Widening the window makes more settlements look like plausible partners for
    the same credit. The interesting question is the failure *mode*: with the
    connected-component matcher this should surface as extra **escalations**
    (honest "I can't tell") rather than wrong matches.
    """
    dataset = build_dataset(n_payments, seed)
    rows = []
    for v in values:
        with _patched_tolerances(date_days=v):
            r = evaluate(dataset)
        esc = r.resolution.classes.get(ExpectedResolution.ESCALATE.value)
        rows.append({
            "date_tolerance_days": v,
            "resolution_accuracy": round(r.resolution.accuracy, 4),
            "critical_errors": r.safety.critical_errors,
            "escalations_predicted": (esc.predicted if esc else 0),
            "false_alarms": r.safety.false_alarms,
        })
    return rows


def date_window_probe(shifts: list[int], seed=7, n_payments=600, n_targets=6) -> list[dict]:
    """Isolate the amount+date matching pass and find its safety boundary.

    The default dataset never really tests the date window: its date-shifted
    credits keep their UTR, so they match on the UTR pass and never reach pass 2.
    This probe removes that crutch — it strips the UTR *and* wipes every digit
    from the narration *and* shifts the date, so the only remaining evidence is
    amount + date.

    What we want to see is not just "it matches", but *how it fails* once the
    shift exceeds ``DATE_TOLERANCE_DAYS``: a trustworthy engine reports the
    settlement as ``missing_bank_credit`` (an honest exception) rather than
    guessing at a wrong counterpart.
    """
    from datetime import timedelta

    rows = []
    for shift in shifts:
        dataset = build_dataset(n_payments, seed)
        gt = dataset.ground_truth
        targets = [
            s for s in dataset.settlements
            if gt["settlements"][s.settlement_id]["anomaly_type"] == AnomalyType.CLEAN.value
            and gt["settlements"][s.settlement_id]["true_bank_txn_id"]
        ][:n_targets]

        for s in targets:
            bank_id = gt["settlements"][s.settlement_id]["true_bank_txn_id"]
            b = dataset.bank_by_id[bank_id]
            b.utr = None
            b.narration = "NEFT CR RAZORPAY SETTLEMENT"  # deliberately digit-free
            b.txn_date = b.txn_date + timedelta(days=shift)

        report = reconcile(dataset)
        by_id = {r.record_id: r for r in report.results}
        outcomes: dict[str, int] = {}
        wrong_match = 0
        for s in targets:
            r = by_id[s.settlement_id]
            outcomes[r.anomaly] = outcomes.get(r.anomaly, 0) + 1
            expected_bank = gt["settlements"][s.settlement_id]["true_bank_txn_id"]
            if r.matched_id is not None and r.matched_id != expected_bank:
                wrong_match += 1

        rows.append({
            "shift_days": shift,
            "within_tolerance": shift <= matcher.DATE_TOLERANCE_DAYS,
            "targets": len(targets),
            "recovered": outcomes.get(AnomalyType.CLEAN.value, 0),
            "honest_exceptions": outcomes.get(AnomalyType.MISSING_BANK_CREDIT.value, 0),
            "wrong_matches": wrong_match,
            "outcomes": outcomes,
        })
    return rows


def _stat(values: list[float]) -> dict:
    if not values:
        return {"mean": None, "min": None, "max": None}
    return {
        "mean": round(sum(values) / len(values), 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


__all__ = [
    "EvaluationResult", "evaluate", "evaluate_seed", "build_dataset",
    "aligned_pairs", "sweep_seeds", "SeedSweep", "throughput_benchmark",
    "stress_test", "STRESS_ANOMALIES", "amount_tolerance_sweep",
    "date_tolerance_sweep", "date_window_probe", "DEFAULT_ANOMALIES",
]
