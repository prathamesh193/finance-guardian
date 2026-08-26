"""Central configuration and finance constants.

This module is the single source of truth for money handling, fee/tax rates,
the settlement cycle, and the reconciliation policy thresholds. Keeping these
in one place means the data generator, the reconciliation engine and the
evaluation harness all agree on the same rules.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"

# --------------------------------------------------------------------------- #
# Money
# --------------------------------------------------------------------------- #
# All monetary values are handled as Decimal quantized to paise (2 dp).
# We never use float for money — rounding drift is unacceptable in finance.
CURRENCY = "INR"
PAISE = Decimal("0.01")


def to_money(value: Decimal | int | float | str) -> Decimal:
    """Coerce a value to a paise-quantized Decimal using bankers-safe rounding."""
    return Decimal(str(value)).quantize(PAISE, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------- #
# Razorpay-like fee model
# --------------------------------------------------------------------------- #
# Gateway fee as a fraction of the gross payment amount, keyed by method.
# (Illustrative rates — documented as project policy, not real Razorpay pricing.)
FEE_RATES: dict[str, Decimal] = {
    "upi": Decimal("0.005"),
    "card": Decimal("0.02"),
    "netbanking": Decimal("0.015"),
    "wallet": Decimal("0.018"),
}
PAYMENT_METHODS = tuple(FEE_RATES.keys())

# GST charged on the gateway fee (not on the transaction amount).
GST_RATE = Decimal("0.18")

# --------------------------------------------------------------------------- #
# Settlement cycle
# --------------------------------------------------------------------------- #
# Payments captured on day D are settled to the bank on day D + N (T+2 default).
SETTLEMENT_DELAY_DAYS = 2

# --------------------------------------------------------------------------- #
# Reconciliation policy (used by the engine on Day 2+; defined here so every
# component shares one definition of "how close is a match").
# --------------------------------------------------------------------------- #
# A bank credit may legitimately post a few days after the settlement date.
DATE_TOLERANCE_DAYS = 3
# Rupee tolerance for benign rounding noise when comparing amounts.
AMOUNT_TOLERANCE = Decimal("1.00")

# Confidence tiers (0-100). Calibrated against the dataset later.
AUTO_MATCH_THRESHOLD = 95  # >= this  -> auto-resolve
REVIEW_THRESHOLD = 80      # >= this  -> AI verification, else human review
UNRESOLVED_THRESHOLD = 60  # <  this  -> unresolved / escalate
