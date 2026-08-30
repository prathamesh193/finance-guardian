"""Deterministic tools the investigation agent is allowed to call.

This module is where the project's central rule is enforced: **the LLM never
calculates anything and never decides anything.** It chooses which of these
tools to call and in what order; the tools do all the arithmetic, lookups and
comparisons in plain Python, reusing the exact same verifier functions the
deterministic engine uses. So the agent cannot invent a number — the worst it can
do is ask an unhelpful question.

Every tool is:

* **read-only** — nothing here mutates the dataset, so an investigation can never
  corrupt the books;
* **JSON-serialisable** — ``Decimal`` is rendered as a string, never a float, so
  no rounding artefact can enter a prompt;
* **audited** — each call is appended to the hash-chained audit log with its
  arguments and result.

``compare_amounts`` exists specifically so the model has no excuse to do mental
arithmetic: if it wants a difference, it must ask for one.
"""

from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal, InvalidOperation
from typing import Any

from backend.config import AMOUNT_TOLERANCE, DATE_TOLERANCE_DAYS, to_money
from backend.reconciliation import verifier
from backend.reconciliation.loader import Dataset
from backend.reconciliation.normalize import best_utr_match_in_narration, digits_only

from .audit import AuditLog


def _m(value: Decimal | None) -> str | None:
    """Money as a string — never a float."""
    return None if value is None else str(value)


def _check(c: verifier.Check) -> dict:
    d = asdict(c)
    for k in ("expected", "actual", "delta"):
        d[k] = _m(d[k])
    return d


# --------------------------------------------------------------------------- #
# Tool descriptions handed to the model
# --------------------------------------------------------------------------- #
TOOL_SPECS: list[dict] = [
    {"name": "get_engine_verdict",
     "args": {"record_id": "str"},
     "description": "What the deterministic engine already concluded about this record, "
                    "with its confidence and stated reasons. Usually the right first call."},
    {"name": "get_settlement",
     "args": {"settlement_id": "str"},
     "description": "Full settlement record: gross, fee, tax, refund, adjustment, net, UTR, "
                    "date, and how many payments it covers."},
    {"name": "get_bank_transaction",
     "args": {"transaction_id": "str"},
     "description": "A bank statement line: date, narration, credit, debit, UTR, balance."},
    {"name": "get_payment",
     "args": {"payment_id": "str"},
     "description": "One payment, with its recorded fee/tax and the fee/tax that were "
                    "expected for its method."},
    {"name": "recompute_settlement",
     "args": {"settlement_id": "str"},
     "description": "Rebuild this settlement from its component payments and report every "
                    "discrepancy. Call this before claiming any amount is wrong."},
    {"name": "list_component_payments",
     "args": {"settlement_id": "str", "limit": "int (optional, default 20)"},
     "description": "The individual payments inside a settlement, flagging any whose fee or "
                    "tax deviates from the expected rate."},
    {"name": "list_refunds_for_settlement",
     "args": {"settlement_id": "str"},
     "description": "Refunds attached to this settlement's payments, compared against the "
                    "refund amount the settlement actually deducted."},
    {"name": "find_candidate_bank_credits",
     "args": {"settlement_id": "str", "amount_tolerance": "str (optional)",
              "date_window": "int (optional)"},
     "description": "Search the bank statement for credits that could correspond to this "
                    "settlement, with the evidence for and against each candidate."},
    {"name": "search_bank_narrations",
     "args": {"query": "str"},
     "description": "Find bank lines whose narration contains a fragment. Useful when a UTR "
                    "is garbled or only partially present in the text."},
    {"name": "recompute_payment_charges",
     "args": {"payment_id": "str"},
     "description": "Re-derive the gateway fee and GST for a payment from its method's "
                    "contracted rate, and report any deviation. Call this before claiming a "
                    "fee or tax figure is wrong."},
    {"name": "find_payments_for_order",
     "args": {"order_id": "str"},
     "description": "Every payment captured against one order. This is how a duplicate "
                    "charge is confirmed or ruled out."},
    {"name": "find_settlements_for_payment",
     "args": {"payment_id": "str"},
     "description": "Which settlement (if any) includes this payment, and whether the "
                    "settlement cycle it should have fallen into exists yet."},
    {"name": "find_candidate_settlements",
     "args": {"transaction_id": "str", "amount_tolerance": "str (optional)",
              "date_window": "int (optional)"},
     "description": "The mirror of find_candidate_bank_credits: given a bank credit, search "
                    "for settlements that could explain it. Use for unexplained credits."},
    {"name": "compare_amounts",
     "args": {"a": "str", "b": "str"},
     "description": "Subtract two amounts exactly. Use this instead of doing arithmetic "
                    "yourself — your own arithmetic is not trusted."},
]

TOOL_NAMES = [t["name"] for t in TOOL_SPECS]

_TARGET_KEYS = ("record_id", "settlement_id", "transaction_id", "payment_id", "order_id")


def _target_of(args: dict) -> str:
    """Which record an audited tool call was about."""
    for key in _TARGET_KEYS:
        if args.get(key):
            return str(args[key])
    return ""


class InvestigationTools:
    """Read-only, audited accessors over a reconciled dataset."""

    def __init__(self, dataset: Dataset, report, audit: AuditLog | None = None):
        self.dataset = dataset
        self.report = report
        # `is not None`, not `or`: an empty AuditLog is falsy (__len__ == 0).
        self.audit = audit if audit is not None else AuditLog()
        self._by_record = {r.record_id: r for r in report.results}
        self.call_count = 0
        # Lazy reverse indexes. Built here rather than on Dataset so the
        # reconciliation engine's hot path stays untouched.
        self._settlement_by_payment: dict[str, str] | None = None
        self._payments_by_order: dict[str, list[str]] | None = None

    @property
    def settlement_by_payment(self) -> dict[str, str]:
        if self._settlement_by_payment is None:
            self._settlement_by_payment = {
                pid: s.settlement_id
                for s in self.dataset.settlements for pid in s.payment_ids
            }
        return self._settlement_by_payment

    @property
    def payments_by_order(self) -> dict[str, list[str]]:
        if self._payments_by_order is None:
            index: dict[str, list[str]] = {}
            for p in self.dataset.payments:
                index.setdefault(p.order_id, []).append(p.payment_id)
            self._payments_by_order = index
        return self._payments_by_order

    # ------------------------------------------------------------- dispatch #
    def call(self, name: str, args: dict | None = None, actor: str = "agent") -> dict:
        """Run a tool by name. Never raises into the agent loop."""
        args = dict(args or {})
        if name not in TOOL_NAMES:
            result = {"error": f"unknown tool '{name}'", "available": TOOL_NAMES}
        else:
            try:
                result = getattr(self, name)(**args)
            except TypeError as exc:
                result = {"error": f"bad arguments for '{name}': {exc}"}
            except (KeyError, AttributeError) as exc:
                result = {"error": f"not found: {exc}"}
            except (InvalidOperation, ValueError) as exc:
                result = {"error": f"invalid value: {exc}"}
        self.call_count += 1
        self.audit.append(actor, "tool_call", _target_of(args),
                          tool=name, args=args, ok="error" not in result)
        return result

    # ------------------------------------------------------------------ tools #
    def get_engine_verdict(self, record_id: str) -> dict:
        r = self._by_record.get(record_id)
        if r is None:
            return {"error": f"no reconciliation result for '{record_id}'"}
        return {
            "record_id": r.record_id,
            "record_type": r.record_type,
            "anomaly_detected": r.anomaly,
            "resolution": r.resolution,
            "tier": r.tier,
            "confidence": r.confidence,
            "matched_id": r.matched_id,
            "amount": _m(r.amount),
            "reasons": list(r.reasons),
        }

    def get_settlement(self, settlement_id: str) -> dict:
        s = self.dataset.settlement_by_id[settlement_id]
        return {
            "settlement_id": s.settlement_id,
            "settlement_date": s.settlement_date.isoformat(),
            "gross_amount": _m(s.gross_amount),
            "fee": _m(s.fee),
            "tax": _m(s.tax),
            "refund_amount": _m(s.refund_amount),
            "adjustment": _m(s.adjustment),
            "net_amount": _m(s.net_amount),
            "utr": s.utr,
            "status": s.status,
            "component_payment_count": len(s.payment_ids),
        }

    def get_bank_transaction(self, transaction_id: str) -> dict:
        b = self.dataset.bank_by_id[transaction_id]
        return {
            "transaction_id": b.transaction_id,
            "txn_date": b.txn_date.isoformat(),
            "narration": b.narration,
            "credit": _m(b.credit),
            "debit": _m(b.debit),
            "utr": b.utr,
            "balance": _m(b.balance),
        }

    def get_payment(self, payment_id: str) -> dict:
        p = self.dataset.payment_by_id[payment_id]
        return {
            "payment_id": p.payment_id,
            "order_id": p.order_id,
            "customer_id": p.customer_id,
            "method": p.method,
            "amount": _m(p.amount),
            "fee_recorded": _m(p.fee),
            "fee_expected": _m(verifier.expected_fee(p)),
            "tax_recorded": _m(p.tax),
            "tax_expected": _m(verifier.expected_tax(p)),
            "captured_at": p.captured_at.isoformat(),
            "status": p.status,
        }

    def recompute_settlement(self, settlement_id: str) -> dict:
        """Rebuild the settlement from its components and report every deviation."""
        s = self.dataset.settlement_by_id[settlement_id]
        checks = [
            verifier.check_settlement_arithmetic(s),
            verifier.check_settlement_components(s, self.dataset.payment_by_id),
            verifier.check_settlement_refunds(s, self.dataset.refunds_by_payment),
        ]
        gross = sum((self.dataset.payment_by_id[p].amount
                     for p in s.payment_ids if p in self.dataset.payment_by_id), Decimal("0"))
        fee = sum((self.dataset.payment_by_id[p].fee
                   for p in s.payment_ids if p in self.dataset.payment_by_id), Decimal("0"))
        tax = sum((self.dataset.payment_by_id[p].tax
                   for p in s.payment_ids if p in self.dataset.payment_by_id), Decimal("0"))
        recomputed_net = to_money(gross - fee - tax - s.refund_amount + s.adjustment)
        return {
            "settlement_id": s.settlement_id,
            "formula": "net = gross - fee - tax - refund + adjustment",
            "from_components": {
                "gross": _m(to_money(gross)), "fee": _m(to_money(fee)), "tax": _m(to_money(tax)),
            },
            "recorded": {
                "gross": _m(s.gross_amount), "fee": _m(s.fee), "tax": _m(s.tax),
                "refund": _m(s.refund_amount), "adjustment": _m(s.adjustment),
                "net": _m(s.net_amount),
            },
            "recomputed_net": _m(recomputed_net),
            "net_delta": _m(to_money(s.net_amount - recomputed_net)),
            "checks": [_check(c) for c in checks],
            "all_checks_passed": all(c.passed for c in checks),
        }

    def list_component_payments(self, settlement_id: str, limit: int = 20) -> dict:
        s = self.dataset.settlement_by_id[settlement_id]
        rows, problems = [], 0
        for pid in s.payment_ids:
            p = self.dataset.payment_by_id.get(pid)
            if p is None:
                continue
            fee_chk = verifier.check_payment_fee(p)
            tax_chk = verifier.check_payment_tax(p)
            bad = not (fee_chk.passed and tax_chk.passed)
            problems += bad
            if len(rows) < int(limit):
                rows.append({
                    "payment_id": p.payment_id, "method": p.method, "amount": _m(p.amount),
                    "fee_recorded": _m(p.fee), "fee_expected": _m(verifier.expected_fee(p)),
                    "tax_recorded": _m(p.tax), "tax_expected": _m(verifier.expected_tax(p)),
                    "fee_ok": fee_chk.passed, "tax_ok": tax_chk.passed,
                })
        return {
            "settlement_id": settlement_id,
            "total_components": len(s.payment_ids),
            "shown": len(rows),
            "payments_with_fee_or_tax_problem": problems,
            "payments": rows,
        }

    def list_refunds_for_settlement(self, settlement_id: str) -> dict:
        s = self.dataset.settlement_by_id[settlement_id]
        rows = []
        total = Decimal("0")
        for pid in s.payment_ids:
            for r in self.dataset.refunds_by_payment.get(pid, []):
                total += r.amount
                rows.append({"refund_id": r.refund_id, "payment_id": r.payment_id,
                             "amount": _m(r.amount), "created_at": r.created_at.isoformat()})
        return {
            "settlement_id": settlement_id,
            "refunds_found": len(rows),
            "refund_total_from_ledger": _m(to_money(total)),
            "refund_amount_deducted_by_settlement": _m(s.refund_amount),
            "delta": _m(to_money(s.refund_amount - total)),
            "matches": abs(s.refund_amount - total) <= AMOUNT_TOLERANCE,
            "refunds": rows,
        }

    def find_candidate_bank_credits(self, settlement_id: str,
                                    amount_tolerance: str | None = None,
                                    date_window: int | None = None) -> dict:
        s = self.dataset.settlement_by_id[settlement_id]
        tol = Decimal(amount_tolerance) if amount_tolerance is not None else AMOUNT_TOLERANCE
        window = int(date_window) if date_window is not None else DATE_TOLERANCE_DAYS

        candidates = []
        for b in self.dataset.bank_transactions:
            if b.credit <= 0:
                continue
            days = (b.txn_date - s.settlement_date).days
            amount_delta = to_money(b.credit - s.net_amount)
            utr_exact = bool(b.utr) and b.utr == s.utr
            narration_score = best_utr_match_in_narration(s.utr, b.narration)
            if not (utr_exact or (abs(amount_delta) <= tol and abs(days) <= window)
                    or narration_score >= 70):
                continue
            candidates.append({
                "transaction_id": b.transaction_id,
                "txn_date": b.txn_date.isoformat(),
                "credit": _m(b.credit),
                "amount_delta_vs_net": _m(amount_delta),
                "days_after_settlement": days,
                "utr_exact_match": utr_exact,
                "utr_similarity_in_narration": round(narration_score, 1),
                "narration": b.narration,
            })
        candidates.sort(key=lambda c: (not c["utr_exact_match"],
                                       abs(Decimal(c["amount_delta_vs_net"])),
                                       abs(c["days_after_settlement"])))
        return {
            "settlement_id": settlement_id,
            "settlement_net": _m(s.net_amount),
            "settlement_date": s.settlement_date.isoformat(),
            "settlement_utr": s.utr,
            "search_amount_tolerance": _m(tol),
            "search_date_window_days": window,
            "candidate_count": len(candidates),
            "candidates": candidates[:10],
            "interpretation": (
                "no candidate found - the credit appears to be missing" if not candidates
                else "exactly one candidate" if len(candidates) == 1
                else "multiple candidates - cannot be resolved without more evidence"),
        }

    def search_bank_narrations(self, query: str) -> dict:
        q = str(query).strip()
        qd = digits_only(q)
        hits = []
        for b in self.dataset.bank_transactions:
            narration = b.narration or ""
            if (q and q.lower() in narration.lower()) or (qd and qd in digits_only(narration)):
                hits.append({"transaction_id": b.transaction_id,
                             "txn_date": b.txn_date.isoformat(),
                             "credit": _m(b.credit), "utr": b.utr, "narration": narration})
        return {"query": q, "match_count": len(hits), "matches": hits[:10]}

    def recompute_payment_charges(self, payment_id: str) -> dict:
        """Re-derive fee and GST from the contracted rate for this payment's method."""
        from backend.config import FEE_RATES, GST_RATE
        p = self.dataset.payment_by_id[payment_id]
        fee_chk = verifier.check_payment_fee(p)
        tax_chk = verifier.check_payment_tax(p)
        return {
            "payment_id": p.payment_id,
            "method": p.method,
            "amount": _m(p.amount),
            "contracted_fee_rate": str(FEE_RATES.get(p.method, "unknown")),
            "gst_rate_on_fee": str(GST_RATE),
            "formula": "fee = amount * fee_rate;  tax = fee_expected * gst_rate",
            "fee_recorded": _m(p.fee),
            "fee_expected": _m(verifier.expected_fee(p)),
            "tax_recorded": _m(p.tax),
            "tax_expected": _m(verifier.expected_tax(p)),
            "checks": [_check(fee_chk), _check(tax_chk)],
            "all_checks_passed": fee_chk.passed and tax_chk.passed,
        }

    def find_payments_for_order(self, order_id: str) -> dict:
        """Every payment against one order — how a duplicate charge is confirmed."""
        pids = self.payments_by_order.get(str(order_id), [])
        rows = []
        for pid in pids:
            p = self.dataset.payment_by_id.get(pid)
            if p is None:
                continue
            rows.append({"payment_id": p.payment_id, "amount": _m(p.amount),
                         "method": p.method, "status": p.status,
                         "captured_at": p.captured_at.isoformat(),
                         "in_settlement": self.settlement_by_payment.get(pid)})
        rows.sort(key=lambda r: r["captured_at"])
        total = sum((Decimal(r["amount"]) for r in rows), Decimal("0"))
        return {
            "order_id": str(order_id),
            "payment_count": len(rows),
            "total_charged": _m(to_money(total)),
            "payments": rows,
            "interpretation": (
                "no payments found for this order" if not rows
                else "single payment - no duplicate" if len(rows) == 1
                else f"{len(rows)} payments on one order - the customer may have been "
                     f"charged {len(rows)} times"),
        }

    def find_settlements_for_payment(self, payment_id: str) -> dict:
        """Whether this payment was ever settled, and when it was due."""
        from datetime import timedelta

        from backend.config import SETTLEMENT_DELAY_DAYS
        p = self.dataset.payment_by_id[payment_id]
        sid = self.settlement_by_payment.get(payment_id)
        expected_date = (p.captured_at + timedelta(days=SETTLEMENT_DELAY_DAYS)).date()
        cycles_on_date = [s.settlement_id for s in self.dataset.settlements
                          if s.settlement_date == expected_date]
        latest = max((s.settlement_date for s in self.dataset.settlements), default=None)
        return {
            "payment_id": payment_id,
            "captured_at": p.captured_at.isoformat(),
            "settlement_delay_days": SETTLEMENT_DELAY_DAYS,
            "expected_settlement_date": expected_date.isoformat(),
            "found_in_settlement": sid,
            "settlement_cycles_on_expected_date": cycles_on_date,
            "latest_settlement_date_in_dataset": latest.isoformat() if latest else None,
            "interpretation": (
                f"settled in {sid}" if sid
                else "not settled, and no settlement cycle exists on the expected date - "
                     "may simply not have run yet" if not cycles_on_date
                else "not settled even though a cycle exists on the expected date - the "
                     "payment was omitted or held"),
        }

    def find_candidate_settlements(self, transaction_id: str,
                                   amount_tolerance: str | None = None,
                                   date_window: int | None = None) -> dict:
        """Mirror of find_candidate_bank_credits: explain an unexpected bank credit."""
        b = self.dataset.bank_by_id[transaction_id]
        tol = Decimal(amount_tolerance) if amount_tolerance is not None else AMOUNT_TOLERANCE
        window = int(date_window) if date_window is not None else DATE_TOLERANCE_DAYS

        candidates = []
        for s in self.dataset.settlements:
            days = (b.txn_date - s.settlement_date).days
            amount_delta = to_money(b.credit - s.net_amount)
            utr_exact = bool(b.utr) and b.utr == s.utr
            narration_score = best_utr_match_in_narration(s.utr, b.narration)
            if not (utr_exact or (abs(amount_delta) <= tol and abs(days) <= window)
                    or narration_score >= 70):
                continue
            candidates.append({
                "settlement_id": s.settlement_id,
                "settlement_date": s.settlement_date.isoformat(),
                "net_amount": _m(s.net_amount),
                "amount_delta_vs_credit": _m(amount_delta),
                "days_after_settlement": days,
                "utr_exact_match": utr_exact,
                "utr_similarity_in_narration": round(narration_score, 1),
                "settlement_utr": s.utr,
            })
        candidates.sort(key=lambda c: (not c["utr_exact_match"],
                                       abs(Decimal(c["amount_delta_vs_credit"])),
                                       abs(c["days_after_settlement"])))
        return {
            "transaction_id": transaction_id,
            "credit": _m(b.credit),
            "txn_date": b.txn_date.isoformat(),
            "bank_utr": b.utr,
            "narration": b.narration,
            "search_amount_tolerance": _m(tol),
            "search_date_window_days": window,
            "candidate_count": len(candidates),
            "candidates": candidates[:10],
            "interpretation": (
                "no settlement explains this credit - it may belong to another account "
                "or product" if not candidates
                else "exactly one candidate" if len(candidates) == 1
                else "multiple candidates - cannot be resolved without more evidence"),
        }

    def compare_amounts(self, a: str, b: str) -> dict:
        da, db = Decimal(str(a)), Decimal(str(b))
        diff = to_money(da - db)
        return {
            "a": _m(da), "b": _m(db),
            "difference": _m(diff),
            "abs_difference": _m(abs(diff)),
            "equal_within_tolerance": abs(diff) <= AMOUNT_TOLERANCE,
            "tolerance": _m(AMOUNT_TOLERANCE),
        }


def tool_catalogue() -> str:
    """Render the tool list for a prompt."""
    lines = []
    for t in TOOL_SPECS:
        args = ", ".join(f"{k}: {v}" for k, v in t["args"].items()) or "none"
        lines.append(f"- {t['name']}({args})\n    {t['description']}")
    return "\n".join(lines)


__all__ = ["InvestigationTools", "TOOL_SPECS", "TOOL_NAMES", "tool_catalogue"]
