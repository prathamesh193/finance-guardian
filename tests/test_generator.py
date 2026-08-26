"""Sanity tests for the synthetic data generator.

These lock in the two properties everything downstream relies on:
1. Determinism — same seed produces identical data.
2. Ground-truth integrity — clean settlements actually reconcile, and the
   arithmetic the engine will later verify holds by construction.
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import to_money  # noqa: E402
from backend.data_generation.generator import generate_dataset  # noqa: E402
from backend.models import AnomalyType  # noqa: E402


def test_determinism():
    a = generate_dataset(n_payments=200, seed=123)
    b = generate_dataset(n_payments=200, seed=123)
    assert [p.payment_id for p in a["payments"]] == [p.payment_id for p in b["payments"]]
    assert a["ground_truth"]["summary"] == b["ground_truth"]["summary"]


def test_clean_settlements_reconcile():
    """For every CLEAN settlement, net == gross-fee-tax-refund+adj AND a bank
    credit exists whose amount equals the net."""
    ds = generate_dataset(n_payments=500, seed=1)
    gt = ds["ground_truth"]
    banks = {b.transaction_id: b for b in ds["bank_transactions"]}
    for s in ds["settlements"]:
        rec = gt["settlements"][s.settlement_id]
        # internal arithmetic always holds
        expected = to_money(s.gross_amount - s.fee - s.tax - s.refund_amount + s.adjustment)
        assert s.net_amount == expected, s.settlement_id
        if rec["anomaly_type"] == AnomalyType.CLEAN.value:
            b = banks[rec["true_bank_txn_id"]]
            assert b.credit == s.net_amount


def test_amount_mismatch_actually_mismatches():
    ds = generate_dataset(n_payments=500, seed=1)
    gt = ds["ground_truth"]
    banks = {b.transaction_id: b for b in ds["bank_transactions"]}
    settlements = {s.settlement_id: s for s in ds["settlements"]}
    found = 0
    for sid, rec in gt["settlements"].items():
        if rec["anomaly_type"] == AnomalyType.AMOUNT_MISMATCH.value:
            found += 1
            b = banks[rec["true_bank_txn_id"]]
            assert b.credit != settlements[sid].net_amount
    assert found > 0


def test_every_record_has_ground_truth():
    ds = generate_dataset(n_payments=300, seed=5)
    gt = ds["ground_truth"]
    for p in ds["payments"]:
        assert p.payment_id in gt["payments"]
    for s in ds["settlements"]:
        assert s.settlement_id in gt["settlements"]
    for b in ds["bank_transactions"]:
        assert b.transaction_id in gt["bank_transactions"]


if __name__ == "__main__":
    test_determinism()
    test_clean_settlements_reconcile()
    test_amount_mismatch_actually_mismatches()
    test_every_record_has_ground_truth()
    print("All generator sanity checks passed.")
