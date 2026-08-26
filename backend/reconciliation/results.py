"""Result types produced by the reconciliation engine.

The engine classifies every record (settlement, bank transaction, payment)
into an *anomaly* and a *resolution*. The resolution vocabulary deliberately
mirrors :class:`backend.models.ExpectedResolution` so the Day-3 evaluation
harness can compare the engine's decision against ground truth by string
equality — no translation layer, no room for a scoring bug to flatter us.

Separately, every record is routed to an operational *tier* based on the
engine's confidence. This is the "bounded autonomy" story: only high-confidence
clean matches are auto-resolved; everything else is queued for the AI agent
(Day 4) or a human. The tier is a policy decision; the resolution is a factual
classification. Keeping them distinct is what lets us report an honest
auto-resolution rate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum


class Resolution(str, Enum):
    """The engine's decision about a record. Mirrors ``ExpectedResolution``."""

    AUTO_MATCH = "auto_match"   # reconciled with high confidence, nothing owed to a human
    EXCEPTION = "exception"     # provably wrong or incomplete — must be raised
    ESCALATE = "escalate"       # genuinely ambiguous — a human must decide


class Tier(str, Enum):
    """Operational routing derived from resolution + confidence.

    This is what makes the autonomy *bounded*: the engine only acts on
    ``AUTO_RESOLVE``; everything else is handed off.
    """

    AUTO_RESOLVE = "auto_resolve"   # confident, clean — the engine resolves it
    AI_VERIFY = "ai_verify"         # matched but low-confidence — AI agent double-checks (Day 4)
    HUMAN_REVIEW = "human_review"   # an exception a human must clear
    UNRESOLVED = "unresolved"       # ambiguous / no evidence — cannot be resolved automatically


class RecordType(str, Enum):
    SETTLEMENT = "settlement"
    BANK_TRANSACTION = "bank_transaction"
    PAYMENT = "payment"


@dataclass
class ReconciliationResult:
    """One decision about one record, with the evidence behind it.

    ``reasons`` is human-readable (drives the UI and the audit log); ``evidence``
    holds the structured numbers (deltas, expected values) that the AI agent and
    the frontend can render without re-deriving them.
    """

    record_type: str            # RecordType value
    record_id: str
    anomaly: str                # AnomalyType value — what the engine believes is wrong (or CLEAN)
    resolution: str             # Resolution value — what the engine decided to do
    tier: str                   # Tier value — where it was routed
    confidence: float           # 0-100, confidence in the *match*
    matched_id: str | None = None   # counterpart id (settlement->bank, payment->settlement)
    amount: Decimal | None = None   # the record's headline amount, for display
    reasons: list[str] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        """JSON-serialisable view (Decimals -> strings) for the API/audit log."""
        return {
            "record_type": self.record_type,
            "record_id": self.record_id,
            "anomaly": self.anomaly,
            "resolution": self.resolution,
            "tier": self.tier,
            "confidence": round(self.confidence, 1),
            "matched_id": self.matched_id,
            "amount": (str(self.amount) if self.amount is not None else None),
            "reasons": list(self.reasons),
            "evidence": _jsonable(self.evidence),
        }


@dataclass
class ReconciliationReport:
    """The full output of one reconciliation run."""

    results: list[ReconciliationResult]
    generated_at: datetime
    duration_seconds: float
    dataset_counts: dict = field(default_factory=dict)

    # -- convenience accessors ------------------------------------------------ #
    def by_type(self, record_type: str) -> list[ReconciliationResult]:
        return [r for r in self.results if r.record_type == record_type]

    def exceptions(self) -> list[ReconciliationResult]:
        return [r for r in self.results if r.resolution == Resolution.EXCEPTION.value]

    def escalations(self) -> list[ReconciliationResult]:
        return [r for r in self.results if r.resolution == Resolution.ESCALATE.value]

    def summary(self) -> dict:
        """Headline operational metrics (throughput + how work was routed).

        Note: these are *operational* stats, not correctness metrics. Precision,
        recall and match accuracy against ground truth are computed by the Day-3
        evaluation harness, which has the labels.
        """
        settlements = self.by_type(RecordType.SETTLEMENT.value)
        n_settle = len(settlements)
        auto = sum(1 for r in settlements if r.resolution == Resolution.AUTO_MATCH.value)

        def _count(field_name: str, results: list[ReconciliationResult]) -> dict:
            out: dict[str, int] = {}
            for r in results:
                key = getattr(r, field_name)
                out[key] = out.get(key, 0) + 1
            return dict(sorted(out.items()))

        total = len(self.results)
        throughput = (total / self.duration_seconds) if self.duration_seconds > 0 else 0.0
        return {
            "records_processed": total,
            "duration_seconds": round(self.duration_seconds, 4),
            "throughput_per_sec": round(throughput, 1),
            "settlements_total": n_settle,
            "settlements_auto_matched": auto,
            "settlement_match_rate": round(100 * auto / n_settle, 1) if n_settle else 0.0,
            "by_resolution": _count("resolution", self.results),
            "by_tier": _count("tier", self.results),
            "by_anomaly": _count("anomaly", self.results),
            "by_type": {
                rt.value: len(self.by_type(rt.value)) for rt in RecordType
            },
        }

    def as_dict(self) -> dict:
        return {
            "generated_at": self.generated_at.isoformat(),
            "summary": self.summary(),
            "results": [r.as_dict() for r in self.results],
        }


def _jsonable(obj):
    """Recursively coerce Decimals (and nested containers) to JSON-safe types."""
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return obj
