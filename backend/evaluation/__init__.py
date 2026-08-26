"""Evaluation harness for Finance Guardian.

Turns the engine's decisions into honest, reviewable numbers:
precision/recall/F1 per class, finance-weighted safety metrics, robustness
across seeds, throughput at scale, and tolerance sensitivity.
"""

from .harness import (
    EvaluationResult,
    SeedSweep,
    amount_tolerance_sweep,
    build_dataset,
    date_tolerance_sweep,
    date_window_probe,
    evaluate,
    evaluate_seed,
    stress_test,
    sweep_seeds,
    throughput_benchmark,
)
from .metrics import (
    ClassificationReport,
    ClassMetrics,
    SafetyMetrics,
    classification_report,
    confusion_matrix,
    safety_metrics,
)

__all__ = [
    "EvaluationResult",
    "SeedSweep",
    "evaluate",
    "evaluate_seed",
    "build_dataset",
    "sweep_seeds",
    "throughput_benchmark",
    "stress_test",
    "amount_tolerance_sweep",
    "date_tolerance_sweep",
    "date_window_probe",
    "ClassificationReport",
    "ClassMetrics",
    "SafetyMetrics",
    "classification_report",
    "confusion_matrix",
    "safety_metrics",
]
