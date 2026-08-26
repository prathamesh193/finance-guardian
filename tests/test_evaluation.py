"""Tests for the evaluation harness.

Two concerns, and the second matters more than the first:

1. **Is the metric math right?** Hand-computed cases, including an asymmetric
   one that would catch a precision/recall transposition (a symmetric test
   cannot).

2. **Can the harness actually fail?** An evaluation that always reports 100% is
   worthless as evidence. Several tests here deliberately feed the scorer wrong
   answers and assert that it catches them — including the exact failure that
   matters in finance (auto-approving a broken record).

Run:  python -m pytest tests/test_evaluation.py
  or:  python tests/test_evaluation.py
"""

from __future__ import annotations

import os
import sys
from copy import deepcopy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.evaluation import build_dataset, evaluate
from backend.evaluation.harness import aligned_pairs
from backend.evaluation.metrics import (
    classification_report,
    confusion_matrix,
    safety_metrics,
)
from backend.reconciliation import reconcile
from backend.reconciliation.results import RecordType


def _approx(a, b, tol=1e-4):
    return abs(a - b) <= tol


# --------------------------------------------------------------------------- #
# 1. metric math (hand-computed)
# --------------------------------------------------------------------------- #
def test_symmetric_case_hand_computed():
    pairs = [("a", "a"), ("a", "a"), ("a", "b"), ("b", "b"), ("b", "a"), ("b", "b")]
    r = classification_report(pairs)
    assert _approx(r.accuracy, 4 / 6)
    for label in ("a", "b"):
        m = r.classes[label]
        assert m.support == 3 and m.predicted == 3 and m.tp == 2
        assert _approx(m.precision, 2 / 3)
        assert _approx(m.recall, 2 / 3)
        assert _approx(m.f1, 2 / 3)


def test_asymmetric_case_catches_precision_recall_swap():
    """4 true X; only 2 predicted X, both correct -> precision 1.0, recall 0.5.

    If precision and recall were ever transposed in the implementation, this is
    the test that fails. A symmetric fixture would pass either way.
    """
    pairs = [("X", "X"), ("X", "X"), ("X", "Y"), ("X", "Y")]
    r = classification_report(pairs)
    X = r.classes["X"]
    assert _approx(X.precision, 1.0), "precision must be tp/predicted"
    assert _approx(X.recall, 0.5), "recall must be tp/support"
    assert _approx(X.f1, 2 / 3)
    assert X.fp == 0 and X.fn == 2


def test_absent_class_metrics_are_undefined_not_zero():
    """A class with no ground-truth support has undefined recall, not 0.0.

    Reporting 0.0 would silently drag macro averages down; reporting None keeps
    the average honest by excluding it.
    """
    pairs = [("X", "X"), ("X", "Y")]
    r = classification_report(pairs)
    assert r.classes["Y"].support == 0
    assert r.classes["Y"].recall is None
    assert r.classes["Y"].precision == 0.0  # predicted once, never correct
    # macro averages consider only classes that actually occur
    assert _approx(r.macro_recall, 0.5)


def test_confusion_matrix_counts():
    pairs = [("a", "a"), ("a", "b"), ("b", "b")]
    m = confusion_matrix(pairs)
    assert m["a"]["a"] == 1 and m["a"]["b"] == 1
    assert m["b"]["b"] == 1 and m["b"]["a"] == 0


def test_misclassifications_listed_and_sorted():
    pairs = [("a", "b")] * 3 + [("b", "a")] * 1 + [("a", "a")] * 5
    r = classification_report(pairs)
    mis = r.misclassifications()
    assert mis[0] == ("a", "b", 3)  # biggest error bucket first
    assert ("b", "a", 1) in mis


# --------------------------------------------------------------------------- #
# 2. safety metrics (the finance-weighted ones)
# --------------------------------------------------------------------------- #
def test_safety_metrics_hand_counted():
    pairs = [
        ("auto_match", "auto_match"),   # correct
        ("auto_match", "exception"),    # false alarm
        ("exception", "auto_match"),    # CRITICAL
        ("escalate", "exception"),      # triage only
        ("exception", "exception"),     # correct
        ("escalate", "auto_match"),     # CRITICAL
    ]
    s = safety_metrics(pairs)
    assert s.truly_clean == 2 and s.needed_human == 4
    assert s.critical_errors == 2
    assert s.false_alarms == 1
    assert s.triage_errors == 1
    assert _approx(s.critical_error_rate, 0.5)
    assert _approx(s.false_alarm_rate, 0.5)
    # 3 records predicted auto_match, only 1 rightly so
    assert _approx(s.auto_match_precision, 1 / 3)


def test_triage_error_is_not_counted_as_critical():
    """Calling an escalate an exception is benign — a human still sees it."""
    s = safety_metrics([("escalate", "exception"), ("exception", "escalate")])
    assert s.critical_errors == 0
    assert s.triage_errors == 2


def test_scorer_punishes_an_engine_that_approves_everything():
    """A rubber-stamp engine must score terribly. Guards against a scorer bug
    that would make any behaviour look acceptable."""
    pairs = [("exception", "auto_match")] * 9 + [("auto_match", "auto_match")]
    s = safety_metrics(pairs)
    assert s.critical_errors == 9
    assert _approx(s.critical_error_rate, 1.0)
    assert _approx(s.auto_match_precision, 0.1)


# --------------------------------------------------------------------------- #
# 3. harness wiring
# --------------------------------------------------------------------------- #
def test_evaluate_covers_every_record():
    dataset = build_dataset(300, seed=5)
    r = evaluate(dataset)
    assert r.records == sum(dataset.counts[k] for k in
                            ("payments", "settlements", "bank_transactions"))
    assert r.resolution.total == r.records
    # per-type totals must reconstruct the whole
    assert sum(v.total for v in r.per_type_resolution.values()) == r.records


def test_aligned_pairs_rejects_missing_ground_truth():
    """A record with no label must raise, not silently vanish from the metrics."""
    dataset = build_dataset(200, seed=11)
    report = reconcile(dataset)
    victim = report.results[0]
    section = {
        RecordType.SETTLEMENT.value: "settlements",
        RecordType.BANK_TRANSACTION.value: "bank_transactions",
        RecordType.PAYMENT.value: "payments",
    }[victim.record_type]
    broken = deepcopy(dataset)
    broken.ground_truth[section].pop(victim.record_id)
    try:
        aligned_pairs(broken, report, "resolution")
    except KeyError:
        return
    raise AssertionError("expected KeyError for a record with no ground truth")


def test_harness_detects_injected_wrong_decisions():
    """THE guard test: corrupt the engine's output and prove the harness notices.

    Without this, a perfect score is unfalsifiable — and therefore meaningless.
    We flip genuine exceptions to ``auto_match`` (the dangerous error) and assert
    the metrics degrade in exactly the way they should.
    """
    dataset = build_dataset(600, seed=3)
    report = reconcile(dataset)

    clean_pairs = aligned_pairs(dataset, report, "resolution")
    baseline = safety_metrics(clean_pairs)
    assert baseline.critical_errors == 0, "baseline should be clean"

    # sabotage: auto-approve five records that genuinely needed a human
    gt = dataset.ground_truth
    section = {
        RecordType.SETTLEMENT.value: "settlements",
        RecordType.BANK_TRANSACTION.value: "bank_transactions",
        RecordType.PAYMENT.value: "payments",
    }
    flipped = 0
    for r in report.results:
        if flipped >= 5:
            break
        truth = gt[section[r.record_type]][r.record_id]["expected_resolution"]
        if truth != "auto_match":
            r.resolution = "auto_match"
            flipped += 1
    assert flipped == 5

    sabotaged = safety_metrics(aligned_pairs(dataset, report, "resolution"))
    assert sabotaged.critical_errors == 5, "harness failed to notice silent failures"
    assert sabotaged.critical_error_rate > 0
    assert sabotaged.auto_match_precision < 1.0


def test_harness_detects_injected_wrong_anomaly_labels():
    """Same guard, for the anomaly-classification metrics."""
    dataset = build_dataset(400, seed=17)
    report = reconcile(dataset)
    assert classification_report(aligned_pairs(dataset, report, "anomaly")).accuracy == 1.0

    for r in report.results[:7]:
        r.anomaly = "definitely_not_a_real_label"
    degraded = classification_report(aligned_pairs(dataset, report, "anomaly"))
    assert degraded.accuracy < 1.0
    assert degraded.total == len(report.results)
    assert any(p == "definitely_not_a_real_label" for _, p, _ in degraded.misclassifications())


# --------------------------------------------------------------------------- #
# 4. end-to-end expectations
# --------------------------------------------------------------------------- #
def test_no_critical_errors_on_default_dataset():
    """The project's core claim, asserted as a test so a regression breaks CI."""
    r = evaluate(build_dataset(1000, seed=42))
    assert r.safety.critical_errors == 0
    assert r.resolution.accuracy == 1.0
    assert r.anomaly.accuracy == 1.0


def test_holds_across_multiple_seeds():
    for seed in (1, 13, 99, 777):
        r = evaluate(build_dataset(400, seed=seed))
        assert r.safety.critical_errors == 0, f"seed {seed} produced a silent failure"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok  {fn.__name__}")
    print(f"\nAll {len(fns)} evaluation tests passed.")
