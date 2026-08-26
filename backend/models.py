"""Domain models and label enums for Finance Guardian.

The four financial record types (payments, refunds, settlements, bank
transactions) mirror how a real payments stack produces data. The enums
describe the *ground truth* the generator injects, so the evaluation harness
can later score the engine's decisions against reality.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum


class AnomalyType(str, Enum):
    """The kind of discrepancy (if any) present on a record.

    ``CLEAN`` and ``UTR_GARBLED`` / ``DATE_SHIFT`` are still expected to be
    auto-matched (they test tolerant/fuzzy matching). The rest are genuine
    exceptions the system must surface rather than silently "resolve".
    """

    CLEAN = "clean"
    UTR_GARBLED = "utr_garbled"                 # bank UTR missing/typo'd in narration
    DATE_SHIFT = "date_shift"                   # bank credit posted a few days late
    AMOUNT_MISMATCH = "amount_mismatch"         # bank credit != settlement net
    MISSING_BANK_CREDIT = "missing_bank_credit"  # settlement never hit the bank
    MISSING_SETTLEMENT = "missing_settlement"   # payment captured but never settled
    DUPLICATE_PAYMENT = "duplicate_payment"     # same charge captured twice
    FEE_DISCREPANCY = "fee_discrepancy"         # fee != expected rate
    TAX_DISCREPANCY = "tax_discrepancy"         # tax != 18% of fee
    REFUND_NOT_REFLECTED = "refund_not_reflected"  # refund exists but not deducted
    AMBIGUOUS_MATCH = "ambiguous_match"         # two candidates, cannot prove which
    UNKNOWN_BANK_CREDIT = "unknown_bank_credit"  # bank credit with no settlement


class ExpectedResolution(str, Enum):
    """What a correct system *should* do with a record."""

    AUTO_MATCH = "auto_match"   # safe to reconcile automatically
    EXCEPTION = "exception"     # must be raised for review (cannot be auto-resolved)
    ESCALATE = "escalate"       # genuinely ambiguous — escalate to a human


@dataclass
class Payment:
    payment_id: str
    order_id: str
    customer_id: str
    customer_name: str
    method: str
    amount: Decimal        # gross amount paid by the customer
    fee: Decimal           # gateway fee
    tax: Decimal           # GST on the fee
    currency: str
    captured_at: datetime
    status: str            # captured | refunded | partially_refunded


@dataclass
class Refund:
    refund_id: str
    payment_id: str
    amount: Decimal
    created_at: datetime
    status: str            # processed


@dataclass
class Settlement:
    settlement_id: str
    settlement_date: date
    gross_amount: Decimal  # sum of component payment amounts
    fee: Decimal           # sum of component fees
    tax: Decimal           # sum of component taxes
    refund_amount: Decimal  # refunds deducted in this settlement
    adjustment: Decimal    # misc adjustment (usually 0)
    net_amount: Decimal    # gross - fee - tax - refund + adjustment
    utr: str               # unique bank reference for the payout
    status: str            # processed
    payment_ids: list[str] = field(default_factory=list)


@dataclass
class BankTransaction:
    transaction_id: str
    txn_date: date
    narration: str         # free-text bank statement line (often messy)
    credit: Decimal
    debit: Decimal
    utr: str | None        # sometimes absent; may only live inside the narration
    balance: Decimal
