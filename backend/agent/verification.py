"""Verify what the model said against what is actually true.

This is the layer that makes an LLM acceptable in a finance workflow. The agent
produces prose; prose is persuasive whether or not it is correct. So before any
finding is shown to a human, every factual claim in it is extracted and checked
against the deterministic tool output that was actually computed.

Three claim types are checked:

* **Money amounts** — must appear in the verified fact set (the values the tools
  returned). A figure the model produced on its own is *unsupported*, and in
  finance an unsupported figure is indistinguishable from a fabricated one.
* **Record identifiers** — must exist in the dataset. A reference to a payment or
  settlement that does not exist is a hard failure, not a rounding issue.
* **Conclusion direction** — a narrative that declares a record clean when the
  deterministic engine flagged it is a contradiction, regardless of how fluent it
  reads.

Deliberate design choice on what counts as a money claim: only figures carrying a
currency marker, thousands separator, or two decimal places. Bare small integers
("2 payments", "3 days later") are prose, not arithmetic, and flagging them would
generate noise that trains a reviewer to ignore this layer — the worst possible
outcome for a safety mechanism.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum

from backend.config import AMOUNT_TOLERANCE

# ₹1,23,456.78 / Rs 44170 / INR 44,170.00
_CURRENCY_AMOUNT = re.compile(r"(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d{1,2})?)", re.IGNORECASE)
# a standalone figure that is clearly monetary: has 2dp or thousands separators
_BARE_AMOUNT = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+\.\d{2})(?![\w])")
# ids look like pay_AbC123 / setl_XYZ789 / txn_00012
_ID_TOKEN = re.compile(r"\b([a-z]{2,6}_[A-Za-z0-9]{3,})\b")

_CLEAN_PHRASES = [
    "no discrepancy", "no discrepancies", "fully reconciled", "reconciles correctly",
    "matches correctly", "no issue", "no issues found", "nothing wrong",
    "correctly settled", "no action needed", "no anomaly",
]


class ClaimStatus(str, Enum):
    SUPPORTED = "supported"        # traceable to a tool result
    UNSUPPORTED = "unsupported"    # model produced a figure we cannot trace
    CONTRADICTED = "contradicted"  # actively conflicts with deterministic truth


@dataclass
class Claim:
    kind: str            # "amount" | "identifier" | "conclusion"
    text: str
    status: ClaimStatus
    detail: str = ""

    def as_dict(self) -> dict:
        return {"kind": self.kind, "text": self.text,
                "status": self.status.value, "detail": self.detail}


@dataclass
class VerificationReport:
    claims: list[Claim] = field(default_factory=list)
    fact_count: int = 0

    @property
    def unsupported(self) -> list[Claim]:
        return [c for c in self.claims if c.status is ClaimStatus.UNSUPPORTED]

    @property
    def contradicted(self) -> list[Claim]:
        return [c for c in self.claims if c.status is ClaimStatus.CONTRADICTED]

    @property
    def trustworthy(self) -> bool:
        """True only if nothing is unsupported or contradicted.

        Intentionally strict: a finding is either fully traceable or it is not
        shown as authoritative.
        """
        return not self.unsupported and not self.contradicted

    @property
    def has_traceable_claims(self) -> bool:
        """Whether there was anything concrete to check at all.

        A finding that cites no figure and no record id is safe to show but has
        not been *confirmed* by anything — claiming otherwise would let vague
        prose earn the same badge as an evidenced one.
        """
        return any(c.status is ClaimStatus.SUPPORTED for c in self.claims)

    @property
    def verdict(self) -> str:
        if self.contradicted:
            return "contradicted"
        if self.unsupported:
            return "unsupported_claims"
        if not self.has_traceable_claims:
            return "no_checkable_claims"
        return "verified"

    def as_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "trustworthy": self.trustworthy,
            "has_traceable_claims": self.has_traceable_claims,
            "claims_checked": len(self.claims),
            "facts_available": self.fact_count,
            "supported": len(self.claims) - len(self.unsupported) - len(self.contradicted),
            "unsupported": [c.as_dict() for c in self.unsupported],
            "contradicted": [c.as_dict() for c in self.contradicted],
        }

    def summary_line(self) -> str:
        if self.verdict == "verified":
            return f"VERIFIED - all {len(self.claims)} claims traceable to computed facts"
        if self.verdict == "no_checkable_claims":
            return ("NO CHECKABLE CLAIMS - the narrative cites no figure or record id, so "
                    "nothing in it could be confirmed against computed facts")
        if self.verdict == "contradicted":
            parts = [f"{len(self.contradicted)} contradicted"]
            if self.unsupported:
                parts.append(f"{len(self.unsupported)} unsupported")
            return (f"CONTRADICTED - {' + '.join(parts)} claim(s) conflict with "
                    f"deterministic results; finding withheld")
        return (f"UNSUPPORTED - {len(self.unsupported)} figure(s) not traceable to any "
                f"tool result; finding withheld")


# --------------------------------------------------------------------------- #
# Fact collection
# --------------------------------------------------------------------------- #
def _to_decimal(token: str) -> Decimal | None:
    try:
        return Decimal(str(token).replace(",", "").strip())
    except (InvalidOperation, ValueError, ArithmeticError):
        return None


def collect_facts(tool_results: list[dict]) -> tuple[set[Decimal], set[str]]:
    """Harvest every number and identifier the tools actually produced.

    Walks nested dicts/lists because tool output is structured. Numbers are kept
    as ``Decimal`` (absolute value too, so a sign flip in prose isn't punished).
    """
    numbers: set[Decimal] = set()
    identifiers: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v)
        elif isinstance(node, bool) or node is None:
            return
        elif isinstance(node, (int, float, Decimal)):
            d = _to_decimal(node)
            if d is not None:
                numbers.add(d)
                numbers.add(abs(d))
        elif isinstance(node, str):
            d = _to_decimal(node)
            if d is not None:
                numbers.add(d)
                numbers.add(abs(d))
            for m in _ID_TOKEN.finditer(node):
                identifiers.add(m.group(1))

    for r in tool_results:
        walk(r)
    return numbers, identifiers


def _amount_supported(value: Decimal, facts: set[Decimal]) -> bool:
    """Supported if it equals a computed fact within tolerance.

    Also accepts a rounded restatement (a model saying "₹44,170" for 44,170.00 is
    being readable, not wrong).
    """
    if value in facts or abs(value) in facts:
        return True
    for f in facts:
        if abs(f - value) <= AMOUNT_TOLERANCE or abs(abs(f) - abs(value)) <= AMOUNT_TOLERANCE:
            return True
        if f == f.to_integral_value() and abs(f) == abs(value):
            return True
    # tolerate rounding to whole rupees
    return any(abs(abs(f).quantize(Decimal("1")) - abs(value)) == 0 for f in facts)


def extract_amount_strings(text: str) -> list[str]:
    out = [m.group(1) for m in _CURRENCY_AMOUNT.finditer(text)]
    out += [m.group(1) for m in _BARE_AMOUNT.finditer(text)]
    seen, unique = set(), []
    for t in out:
        if t not in seen:
            seen.add(t)
            unique.append(t)
    return unique


# --------------------------------------------------------------------------- #
# Verification
# --------------------------------------------------------------------------- #
def verify_finding(
    text: str,
    tool_results: list[dict],
    known_ids: set[str] | None = None,
    engine_resolution: str | None = None,
) -> VerificationReport:
    """Check an LLM finding against deterministic facts.

    ``known_ids`` should be every identifier in the dataset; ids mentioned by the
    model that are absent from it are treated as fabricated entities.
    """
    numbers, tool_ids = collect_facts(tool_results)
    report = VerificationReport(fact_count=len(numbers))
    if not text or not text.strip():
        return report

    # --- money claims
    for token in extract_amount_strings(text):
        value = _to_decimal(token)
        if value is None:
            continue
        if _amount_supported(value, numbers):
            report.claims.append(Claim("amount", token, ClaimStatus.SUPPORTED))
        else:
            report.claims.append(Claim(
                "amount", token, ClaimStatus.UNSUPPORTED,
                "no tool result produced this figure; the model may have computed "
                "or invented it"))

    # --- identifier claims
    #
    # `_ID_TOKEN` is deliberately generic (``prefix_suffix``), so it also matches
    # the agent's own vocabulary — the action keyword ``call_tool`` and tool names
    # like ``get_settlement``. Those are not dataset records and must never be
    # flagged as fabricated ones. Rather than maintain a stop-list of protocol
    # words, we key off the *prefixes real records actually use* (pay_, setl_,
    # txn_/bank_, rfnd_, order_, ...), derived from the known universe. A token is
    # only treated as a record-id claim if it shares one of those prefixes; if its
    # prefix is unknown (``call_``, ``get_``, ``amount_``) it is not an identifier
    # claim at all. A genuinely fabricated id (``setl_FAKE123``) still uses a real
    # prefix, so this stays strict where it matters.
    universe = set(known_ids or set()) | tool_ids
    if universe:
        valid_prefixes = {ident.split("_", 1)[0] for ident in universe if "_" in ident}
        for m in _ID_TOKEN.finditer(text):
            ident = m.group(1)
            if ident in universe:
                report.claims.append(Claim("identifier", ident, ClaimStatus.SUPPORTED))
            elif ident.split("_", 1)[0] in valid_prefixes:
                report.claims.append(Claim(
                    "identifier", ident, ClaimStatus.CONTRADICTED,
                    "this record does not exist in the dataset"))
            # else: id-shaped but uses no real record prefix (a tool name or the
            # call_tool protocol keyword) — not a claim about a record, so ignore.

    # --- conclusion direction
    if engine_resolution and engine_resolution != "auto_match":
        lowered = text.lower()
        for phrase in _CLEAN_PHRASES:
            if phrase in lowered:
                report.claims.append(Claim(
                    "conclusion", phrase, ClaimStatus.CONTRADICTED,
                    f"narrative implies the record is clean, but the engine "
                    f"classified it as '{engine_resolution}'"))
                break

    return report


def dataset_identifiers(dataset) -> set[str]:
    """Every id in the dataset — the universe a valid finding may refer to."""
    ids: set[str] = set()
    ids.update(dataset.payment_by_id.keys())
    ids.update(dataset.settlement_by_id.keys())
    ids.update(dataset.bank_by_id.keys())
    for refunds in dataset.refunds_by_payment.values():
        ids.update(r.refund_id for r in refunds)
    return ids


__all__ = [
    "ClaimStatus", "Claim", "VerificationReport", "verify_finding",
    "collect_facts", "dataset_identifiers", "extract_amount_strings",
]
