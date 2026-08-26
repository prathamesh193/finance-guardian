"""Deterministic verification of the money math.

Matching finds *which* records belong together; verification proves they
actually reconcile. Every check here is pure arithmetic on ``Decimal`` values —
no heuristics, no model calls. This is the "source of truth" layer: the AI agent
(Day 4) may *explain* a failure, but it can never overturn one of these results.

Each function returns a small ``Check`` describing what was tested, whether it
passed, and the numbers involved — so the reason can be shown to a user and
logged verbatim.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from backend.config import AMOUNT_TOLERANCE, FEE_RATES, GST_RATE, to_money
from backend.models import BankTransaction, Payment, Refund, Settlement


@dataclass
class Check:
    name: str
    passed: bool
    detail: str
    expected: Decimal | None = None
    actual: Decimal | None = None
    delta: Decimal | None = None


def _close(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= AMOUNT_TOLERANCE


# --------------------------------------------------------------------------- #
# Payment-level
# --------------------------------------------------------------------------- #
def expected_fee(payment: Payment) -> Decimal:
    """Fee the gateway *should* have charged for this method and amount."""
    rate = FEE_RATES.get(payment.method, Decimal("0"))
    return to_money(payment.amount * rate)


def expected_tax(payment: Payment) -> Decimal:
    """GST that *should* sit on the correct fee (derived from the expected fee,
    not the observed one — so a bad fee doesn't cascade into a phantom tax flag)."""
    return to_money(expected_fee(payment) * GST_RATE)


def check_payment_fee(payment: Payment) -> Check:
    exp = expected_fee(payment)
    ok = _close(payment.fee, exp)
    return Check(
        name="payment_fee",
        passed=ok,
        detail=(
            f"fee {payment.fee} matches expected {exp} "
            f"({payment.method} @ {FEE_RATES.get(payment.method)})"
            if ok
            else f"fee {payment.fee} != expected {exp} for {payment.method}"
        ),
        expected=exp,
        actual=payment.fee,
        delta=to_money(payment.fee - exp),
    )


def check_payment_tax(payment: Payment) -> Check:
    exp = expected_tax(payment)
    ok = _close(payment.tax, exp)
    return Check(
        name="payment_tax",
        passed=ok,
        detail=(
            f"tax {payment.tax} matches expected {exp} (18% of fee)"
            if ok
            else f"tax {payment.tax} != expected {exp} (18% of correct fee)"
        ),
        expected=exp,
        actual=payment.tax,
        delta=to_money(payment.tax - exp),
    )


# --------------------------------------------------------------------------- #
# Settlement-level
# --------------------------------------------------------------------------- #
def check_settlement_arithmetic(s: Settlement) -> Check:
    """Internal identity: net == gross - fee - tax - refund + adjustment."""
    exp = to_money(s.gross_amount - s.fee - s.tax - s.refund_amount + s.adjustment)
    ok = _close(exp, s.net_amount)
    return Check(
        name="settlement_arithmetic",
        passed=ok,
        detail=(
            f"net {s.net_amount} = {s.gross_amount} - {s.fee} - {s.tax} "
            f"- {s.refund_amount} + {s.adjustment}"
            if ok
            else f"net {s.net_amount} != recomputed {exp}"
        ),
        expected=exp,
        actual=s.net_amount,
        delta=to_money(s.net_amount - exp),
    )


def check_settlement_components(s: Settlement, payment_by_id: dict[str, Payment]) -> Check:
    """The settlement's gross/fee/tax must equal the sum of its component payments."""
    members = [payment_by_id[pid] for pid in s.payment_ids if pid in payment_by_id]
    gross = to_money(sum((p.amount for p in members), Decimal("0")))
    fee = to_money(sum((p.fee for p in members), Decimal("0")))
    tax = to_money(sum((p.tax for p in members), Decimal("0")))
    ok = _close(gross, s.gross_amount) and _close(fee, s.fee) and _close(tax, s.tax)
    return Check(
        name="settlement_components",
        passed=ok,
        detail=(
            f"component sums match (gross {gross}, fee {fee}, tax {tax})"
            if ok
            else f"component sums gross {gross}/fee {fee}/tax {tax} "
            f"!= settlement {s.gross_amount}/{s.fee}/{s.tax}"
        ),
        expected=gross,
        actual=s.gross_amount,
        delta=to_money(s.gross_amount - gross),
    )


def check_settlement_refunds(s: Settlement, refunds_by_payment: dict[str, list[Refund]]) -> Check:
    """Every refund on a settled payment must be deducted in the settlement.

    Catches ``refund_not_reflected``: a refund exists in the refunds ledger for
    one of the settlement's payments, but ``refund_amount`` never accounted for
    it (so the merchant was over-paid).
    """
    actual = Decimal("0")
    for pid in s.payment_ids:
        for r in refunds_by_payment.get(pid, []):
            actual += r.amount
    actual = to_money(actual)
    ok = _close(actual, s.refund_amount)
    return Check(
        name="settlement_refunds",
        passed=ok,
        detail=(
            f"refunds deducted ({s.refund_amount}) match the ledger ({actual})"
            if ok
            else f"ledger has {actual} of refunds but settlement deducted only {s.refund_amount}"
        ),
        expected=actual,
        actual=s.refund_amount,
        delta=to_money(actual - s.refund_amount),
    )


def check_bank_amount(s: Settlement, bank: BankTransaction) -> Check:
    """The matched bank credit must equal the settlement's net payout."""
    ok = _close(bank.credit, s.net_amount)
    return Check(
        name="bank_amount",
        passed=ok,
        detail=(
            f"bank credit {bank.credit} matches net {s.net_amount}"
            if ok
            else f"bank credit {bank.credit} != net {s.net_amount}"
        ),
        expected=s.net_amount,
        actual=bank.credit,
        delta=to_money(bank.credit - s.net_amount),
    )
