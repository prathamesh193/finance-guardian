"""Tests for the deterministic reconciliation engine.

Two layers:

* **Micro-cases** — tiny hand-built datasets, one per anomaly, that document the
  engine's contract in isolation (a clean pair auto-matches, an amount mismatch
  is raised, a garbled UTR is still recovered, twins are escalated, ...).
* **Integration** — run the engine over a full seeded dataset and assert it
  agrees with ground truth, is deterministic, and never depends on the labels.

Run:  python -m pytest tests/test_reconciliation.py
  or:  python tests/test_reconciliation.py
"""

from __future__ import annotations

import os
import sys
from datetime import date, datetime
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.config import FEE_RATES, GST_RATE, to_money
from backend.data_generation.generator import generate_dataset
from backend.models import BankTransaction, Payment, Refund, Settlement
from backend.reconciliation import reconcile
from backend.reconciliation.loader import Dataset
from backend.reconciliation.results import RecordType

# --------------------------------------------------------------------------- #
# builders (mirror the generator's arithmetic so micro-datasets are realistic)
# --------------------------------------------------------------------------- #
_SEQ = 0


def _uid(prefix: str) -> str:
    global _SEQ
    _SEQ += 1
    return f"{prefix}{_SEQ:06d}"


def mk_payment(amount, method="upi", fee=None, tax=None, order_id=None) -> Payment:
    amount = to_money(amount)
    real_fee = to_money(amount * FEE_RATES[method])
    real_tax = to_money(real_fee * GST_RATE)
    return Payment(
        payment_id=_uid("pay_"),
        order_id=order_id or _uid("order_"),
        customer_id=_uid("cust_"),
        customer_name="Test Merchant",
        method=method,
        amount=amount,
        fee=to_money(fee) if fee is not None else real_fee,
        tax=to_money(tax) if tax is not None else real_tax,
        currency="INR",
        captured_at=datetime(2026, 4, 1, 10, 0, 0),
        status="captured",
    )


def mk_settlement(payments, utr, sdate=date(2026, 4, 3), refund_amount="0", adjustment="0") -> Settlement:
    gross = to_money(sum((p.amount for p in payments), Decimal("0")))
    fee = to_money(sum((p.fee for p in payments), Decimal("0")))
    tax = to_money(sum((p.tax for p in payments), Decimal("0")))
    refund_amount = to_money(refund_amount)
    adjustment = to_money(adjustment)
    net = to_money(gross - fee - tax - refund_amount + adjustment)
    return Settlement(
        settlement_id=_uid("setl_"),
        settlement_date=sdate,
        gross_amount=gross, fee=fee, tax=tax,
        refund_amount=refund_amount, adjustment=adjustment, net_amount=net,
        utr=utr, status="processed",
        payment_ids=[p.payment_id for p in payments],
    )


def mk_bank(settlement, credit=None, txn_date=None, utr="__same__", narration=None) -> BankTransaction:
    credit = settlement.net_amount if credit is None else to_money(credit)
    utr = settlement.utr if utr == "__same__" else utr
    return BankTransaction(
        transaction_id=_uid("bank_"),
        txn_date=txn_date or settlement.settlement_date,
        narration=narration if narration is not None else f"NEFT-{settlement.utr}-RAZORPAY",
        credit=credit, debit=Decimal("0.00"),
        utr=utr, balance=Decimal("0.00"),
    )


def ds(payments=None, refunds=None, settlements=None, banks=None) -> Dataset:
    return Dataset(payments or [], refunds or [], settlements or [], banks or [], ground_truth=None)


def result_for(report, record_id):
    return next(r for r in report.results if r.record_id == record_id)


# --------------------------------------------------------------------------- #
# micro-cases
# --------------------------------------------------------------------------- #
def test_clean_pair_auto_matches():
    p = mk_payment("1000.00")
    s = mk_settlement([p], utr="1234567890123456")
    b = mk_bank(s)
    report = reconcile(ds([p], [], [s], [b]))
    r = result_for(report, s.settlement_id)
    assert r.anomaly == "clean" and r.resolution == "auto_match"
    assert r.confidence == 100.0 and r.matched_id == b.transaction_id


def test_amount_mismatch_is_exception():
    p = mk_payment("5000.00")
    s = mk_settlement([p], utr="2234567890123456")
    b = mk_bank(s, credit=s.net_amount - Decimal("250.00"))  # short credit
    report = reconcile(ds([p], [], [s], [b]))
    r = result_for(report, s.settlement_id)
    assert r.anomaly == "amount_mismatch" and r.resolution == "exception"
    assert r.tier == "human_review"


def test_missing_bank_credit_is_exception():
    p = mk_payment("3000.00")
    s = mk_settlement([p], utr="3234567890123456")
    report = reconcile(ds([p], [], [s], []))  # no bank txn at all
    r = result_for(report, s.settlement_id)
    assert r.anomaly == "missing_bank_credit" and r.resolution == "exception"


def test_date_shift_within_window_auto_matches():
    p = mk_payment("2000.00")
    s = mk_settlement([p], utr="4234567890123456")
    b = mk_bank(s, txn_date=date(2026, 4, 5))  # +2 days, UTR intact
    report = reconcile(ds([p], [], [s], [b]))
    r = result_for(report, s.settlement_id)
    assert r.anomaly == "date_shift" and r.resolution == "auto_match"


def test_garbled_utr_recovered_by_amount_date():
    p = mk_payment("7500.00")
    s = mk_settlement([p], utr="5234567890123456")
    # bank UTR field absent; reference chunked + one digit flipped inside narration
    b = mk_bank(s, utr=None, narration="RZP STLMNT 5234 5678 9012 3457")
    report = reconcile(ds([p], [], [s], [b]))
    r = result_for(report, s.settlement_id)
    assert r.anomaly == "utr_garbled" and r.resolution == "auto_match"


def test_ambiguous_twins_are_escalated():
    p1, p2 = mk_payment("9000.00"), mk_payment("4000.00")
    s1 = mk_settlement([p1], utr="6234567890123456", sdate=date(2026, 4, 3))
    s2 = mk_settlement([p2], utr="7234567890123456", sdate=date(2026, 4, 3))
    # force identical net + date, strip UTRs from both credits -> indistinguishable
    s2.adjustment = to_money(s1.net_amount - s2.net_amount)
    s2.net_amount = s1.net_amount
    b1 = mk_bank(s1, utr=None, narration="NEFT CR RAZORPAY SETTLEMENT")
    b2 = mk_bank(s2, utr=None, narration="NEFT CR RAZORPAY SETTLEMENT")
    report = reconcile(ds([p1, p2], [], [s1, s2], [b1, b2]))
    assert result_for(report, s1.settlement_id).resolution == "escalate"
    assert result_for(report, s2.settlement_id).resolution == "escalate"
    assert result_for(report, b1.transaction_id).anomaly == "ambiguous_match"


def test_unknown_bank_credit_is_exception():
    p = mk_payment("1000.00")
    s = mk_settlement([p], utr="8234567890123456")
    b = mk_bank(s)
    orphan = BankTransaction(
        transaction_id=_uid("bank_"), txn_date=date(2026, 4, 4),
        narration="NEFT CR FROM SOMEONE", credit=to_money("55555.55"),
        debit=Decimal("0.00"), utr=None, balance=Decimal("0.00"),
    )
    report = reconcile(ds([p], [], [s], [b, orphan]))
    assert result_for(report, orphan.transaction_id).anomaly == "unknown_bank_credit"
    assert result_for(report, orphan.transaction_id).resolution == "exception"


def test_fee_discrepancy_flagged_without_false_tax_flag():
    # over-charged fee, but tax still consistent with the *correct* fee
    p = mk_payment("10000.00", method="card")
    p.fee = to_money(p.fee * Decimal("2"))  # corrupt only the fee
    s = mk_settlement([p], utr="9234567890123456")
    b = mk_bank(s)
    report = reconcile(ds([p], [], [s], [b]))
    r = result_for(report, p.payment_id)
    assert r.anomaly == "fee_discrepancy" and r.resolution == "exception"


def test_duplicate_payment_flagged():
    p = mk_payment("2500.00")
    dup = mk_payment("2500.00", order_id=p.order_id)  # same order, second charge
    s = mk_settlement([p], utr="1034567890123456")     # only the original is settled
    b = mk_bank(s)
    report = reconcile(ds([p, dup], [], [s], [b]))
    assert result_for(report, dup.payment_id).anomaly == "duplicate_payment"
    assert result_for(report, p.payment_id).anomaly == "clean"


def test_refund_not_reflected_flagged():
    p = mk_payment("8000.00")
    s = mk_settlement([p], utr="1134567890123456", refund_amount="0")  # deducted nothing
    b = mk_bank(s)
    # a refund exists in the ledger for this payment but was never deducted
    refund = Refund(refund_id=_uid("rfnd_"), payment_id=p.payment_id,
                    amount=to_money("2000.00"), created_at=datetime(2026, 4, 3), status="processed")
    report = reconcile(ds([p], [refund], [s], [b]))
    r = result_for(report, s.settlement_id)
    assert r.anomaly == "refund_not_reflected" and r.resolution == "exception"


# --------------------------------------------------------------------------- #
# integration
# --------------------------------------------------------------------------- #
def _dataset_from_generator(seed=42, n=1000) -> Dataset:
    d = generate_dataset(n_payments=n, seed=seed)
    return Dataset(d["payments"], d["refunds"], d["settlements"],
                   d["bank_transactions"], ground_truth=d["ground_truth"])


def test_full_coverage_one_result_per_record():
    dataset = _dataset_from_generator()
    report = reconcile(dataset)
    assert len(report.by_type(RecordType.PAYMENT.value)) == len(dataset.payments)
    assert len(report.by_type(RecordType.SETTLEMENT.value)) == len(dataset.settlements)
    assert len(report.by_type(RecordType.BANK_TRANSACTION.value)) == len(dataset.bank_transactions)


def test_agrees_with_ground_truth():
    dataset = _dataset_from_generator()
    report = reconcile(dataset)
    gt = dataset.ground_truth
    section = {
        RecordType.SETTLEMENT.value: "settlements",
        RecordType.BANK_TRANSACTION.value: "bank_transactions",
        RecordType.PAYMENT.value: "payments",
    }
    res_ok = anom_ok = total = 0
    for r in report.results:
        rec = gt[section[r.record_type]].get(r.record_id)
        assert rec is not None, f"no ground truth for {r.record_id}"
        total += 1
        res_ok += (r.resolution == rec["expected_resolution"])
        anom_ok += (r.anomaly == rec["anomaly_type"])
    # The engine is designed against the generator's semantics, so on labelled
    # synthetic data it should be exact. (Real-world caveat lives in EVALUATION.md.)
    assert res_ok == total, f"resolution agreement {res_ok}/{total}"
    assert anom_ok == total, f"anomaly agreement {anom_ok}/{total}"


def test_deterministic():
    dataset = _dataset_from_generator()
    a = reconcile(dataset)
    b = reconcile(dataset)
    assert [r.as_dict() for r in a.results] == [r.as_dict() for r in b.results]


def test_ignores_ground_truth_when_absent():
    """Same decisions whether or not labels are attached — proves no leakage."""
    d = generate_dataset(n_payments=400, seed=13)
    with_gt = Dataset(d["payments"], d["refunds"], d["settlements"],
                      d["bank_transactions"], ground_truth=d["ground_truth"])
    without_gt = Dataset(d["payments"], d["refunds"], d["settlements"],
                         d["bank_transactions"], ground_truth=None)
    ra = {r.record_id: (r.anomaly, r.resolution) for r in reconcile(with_gt).results}
    rb = {r.record_id: (r.anomaly, r.resolution) for r in reconcile(without_gt).results}
    assert ra == rb


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok  {fn.__name__}")
    print(f"\nAll {len(fns)} reconciliation tests passed.")
