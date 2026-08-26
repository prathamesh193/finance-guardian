"""Deterministic reconciliation engine for Finance Guardian.

Public surface:
    reconcile(dataset)      -> ReconciliationReport
    reconcile_dir(path)     -> ReconciliationReport   (load from disk, then reconcile)
    load_dataset(path)      -> Dataset
"""

from .engine import reconcile, reconcile_dir
from .loader import Dataset, load_dataset
from .results import (
    ReconciliationReport,
    ReconciliationResult,
    RecordType,
    Resolution,
    Tier,
)

__all__ = [
    "reconcile",
    "reconcile_dir",
    "load_dataset",
    "Dataset",
    "ReconciliationReport",
    "ReconciliationResult",
    "RecordType",
    "Resolution",
    "Tier",
]
