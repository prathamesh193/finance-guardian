"""Classification metrics, computed from first principles.

This module is deliberately dependency-free and I/O-free: it turns a list of
``(truth, prediction)`` label pairs into precision, recall, F1 and a confusion
matrix, and nothing else. It is unit-tested against hand-computed numbers
(``tests/test_evaluation.py``) because a bug *here* would silently flatter every
result the project reports — the one failure mode that would destroy the
project's credibility.

Conventions (stated explicitly so the numbers are unambiguous):

* Metrics are one-vs-rest, per class.
* ``recall = tp / support``; undefined (``None``) when a class never occurs in
  the ground truth.
* ``precision = tp / predicted``; undefined (``None``) when the engine never
  predicted that class. Note that when a class *does* occur but is never
  predicted, precision is reported as ``0.0`` rather than ``None`` — we found
  none of them, which is a real failure, not an absent measurement.
* Macro averages are taken over classes with ``support > 0`` only, so absent
  labels cannot inflate them.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ClassMetrics:
    """One-vs-rest metrics for a single label."""

    label: str
    support: int            # how many records truly have this label
    predicted: int          # how many records the engine gave this label
    tp: int
    fp: int
    fn: int
    precision: float | None
    recall: float | None
    f1: float | None

    def as_dict(self) -> dict:
        return {
            "label": self.label,
            "support": self.support,
            "predicted": self.predicted,
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "precision": _r(self.precision),
            "recall": _r(self.recall),
            "f1": _r(self.f1),
        }


@dataclass
class ClassificationReport:
    """Full multi-class report over a set of (truth, prediction) pairs."""

    classes: dict[str, ClassMetrics]
    confusion: dict[str, dict[str, int]]   # confusion[true][predicted] = count
    total: int
    correct: int
    labels: list[str] = field(default_factory=list)

    @property
    def accuracy(self) -> float:
        return (self.correct / self.total) if self.total else 0.0

    def _macro(self, attr: str) -> float | None:
        """Mean of a metric across classes that actually occur in the truth."""
        vals = [
            getattr(m, attr)
            for m in self.classes.values()
            if m.support > 0 and getattr(m, attr) is not None
        ]
        return (sum(vals) / len(vals)) if vals else None

    @property
    def macro_precision(self) -> float | None:
        return self._macro("precision")

    @property
    def macro_recall(self) -> float | None:
        return self._macro("recall")

    @property
    def macro_f1(self) -> float | None:
        return self._macro("f1")

    def misclassifications(self) -> list[tuple[str, str, int]]:
        """Every (true, predicted, count) cell where the engine was wrong."""
        out = [
            (t, p, n)
            for t, row in self.confusion.items()
            for p, n in row.items()
            if t != p and n > 0
        ]
        return sorted(out, key=lambda x: -x[2])

    def as_dict(self) -> dict:
        return {
            "total": self.total,
            "correct": self.correct,
            "accuracy": _r(self.accuracy),
            "macro_precision": _r(self.macro_precision),
            "macro_recall": _r(self.macro_recall),
            "macro_f1": _r(self.macro_f1),
            "classes": {k: v.as_dict() for k, v in self.classes.items()},
            "confusion": self.confusion,
            "misclassifications": [
                {"true": t, "predicted": p, "count": n} for t, p, n in self.misclassifications()
            ],
        }


def confusion_matrix(pairs: list[tuple[str, str]], labels: list[str] | None = None) -> dict:
    """Build ``confusion[true][predicted] = count`` over every observed label."""
    if labels is None:
        labels = sorted({t for t, _ in pairs} | {p for _, p in pairs})
    matrix = {t: {p: 0 for p in labels} for t in labels}
    for truth, pred in pairs:
        matrix.setdefault(truth, {p: 0 for p in labels})
        matrix[truth][pred] = matrix[truth].get(pred, 0) + 1
    return matrix


def classification_report(
    pairs: list[tuple[str, str]],
    labels: list[str] | None = None,
) -> ClassificationReport:
    """Compute per-class precision/recall/F1 plus a confusion matrix."""
    if labels is None:
        labels = sorted({t for t, _ in pairs} | {p for _, p in pairs})

    support: dict[str, int] = {c: 0 for c in labels}
    predicted: dict[str, int] = {c: 0 for c in labels}
    tp: dict[str, int] = {c: 0 for c in labels}

    correct = 0
    for truth, pred in pairs:
        support[truth] = support.get(truth, 0) + 1
        predicted[pred] = predicted.get(pred, 0) + 1
        if truth == pred:
            tp[truth] = tp.get(truth, 0) + 1
            correct += 1

    classes: dict[str, ClassMetrics] = {}
    for c in labels:
        s, pr, t = support.get(c, 0), predicted.get(c, 0), tp.get(c, 0)
        fp, fn = pr - t, s - t

        if s == 0 and pr == 0:
            continue  # label appears nowhere; nothing to report

        # recall: undefined only if the class never occurs in the truth
        recall = (t / s) if s > 0 else None
        # precision: undefined only if never predicted AND never occurs
        if pr > 0:
            precision = t / pr
        else:
            precision = 0.0 if s > 0 else None

        if precision is None or recall is None or (precision + recall) == 0:
            f1 = 0.0 if (precision is not None and recall is not None) else None
        else:
            f1 = 2 * precision * recall / (precision + recall)

        classes[c] = ClassMetrics(
            label=c, support=s, predicted=pr, tp=t, fp=fp, fn=fn,
            precision=precision, recall=recall, f1=f1,
        )

    return ClassificationReport(
        classes=classes,
        confusion=confusion_matrix(pairs, labels),
        total=len(pairs),
        correct=correct,
        labels=list(labels),
    )


# --------------------------------------------------------------------------- #
# Finance-specific safety metrics
# --------------------------------------------------------------------------- #
@dataclass
class SafetyMetrics:
    """Error metrics weighted by *real-world cost*, not just accuracy.

    In finance the three ways to be wrong are not equally bad, so we count them
    separately instead of hiding them inside one accuracy number:

    * **critical (silent failure)** — truth says this needed a human
      (exception/escalate) but the engine auto-matched it. Money was quietly
      signed off as correct when it wasn't. This is the metric that must be
      **zero**; everything else is a tuning question.
    * **false alarm** — truth says it was clean, engine flagged it. Costs a
      human some wasted time. Undesirable but safe.
    * **triage error** — engine correctly withheld the record from
      auto-resolution but put it in the wrong queue (called an ``escalate`` an
      ``exception`` or vice versa). Benign: a human still sees it.
    """

    total: int
    needed_human: int          # truth in {exception, escalate}
    truly_clean: int           # truth == auto_match
    critical_errors: int
    false_alarms: int
    triage_errors: int

    @property
    def critical_error_rate(self) -> float:
        """Share of records needing a human that were wrongly auto-matched."""
        return (self.critical_errors / self.needed_human) if self.needed_human else 0.0

    @property
    def false_alarm_rate(self) -> float:
        """Share of genuinely clean records that were needlessly flagged."""
        return (self.false_alarms / self.truly_clean) if self.truly_clean else 0.0

    @property
    def auto_match_precision(self) -> float | None:
        """Of everything auto-matched, how much was genuinely safe to auto-match.

        This is the project's headline trust number: 100% means the engine never
        signed off on a broken record.
        """
        auto_predicted = (self.truly_clean - self.false_alarms) + self.critical_errors
        if auto_predicted == 0:
            return None
        return (self.truly_clean - self.false_alarms) / auto_predicted

    def as_dict(self) -> dict:
        return {
            "total": self.total,
            "needed_human": self.needed_human,
            "truly_clean": self.truly_clean,
            "critical_errors": self.critical_errors,
            "critical_error_rate": _r(self.critical_error_rate),
            "false_alarms": self.false_alarms,
            "false_alarm_rate": _r(self.false_alarm_rate),
            "triage_errors": self.triage_errors,
            "auto_match_precision": _r(self.auto_match_precision),
        }


def safety_metrics(
    pairs: list[tuple[str, str]],
    safe_label: str = "auto_match",
) -> SafetyMetrics:
    """Split resolution errors into critical / false-alarm / triage buckets."""
    critical = false_alarm = triage = 0
    needed_human = truly_clean = 0

    for truth, pred in pairs:
        truth_safe = truth == safe_label
        pred_safe = pred == safe_label
        if truth_safe:
            truly_clean += 1
        else:
            needed_human += 1

        if truth == pred:
            continue
        if not truth_safe and pred_safe:
            critical += 1
        elif truth_safe and not pred_safe:
            false_alarm += 1
        else:
            triage += 1  # both non-safe, but different queues

    return SafetyMetrics(
        total=len(pairs),
        needed_human=needed_human,
        truly_clean=truly_clean,
        critical_errors=critical,
        false_alarms=false_alarm,
        triage_errors=triage,
    )


def _r(value: float | None, places: int = 4) -> float | None:
    return None if value is None else round(value, places)
