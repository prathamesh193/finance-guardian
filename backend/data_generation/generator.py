"""Seeded synthetic finance data generator with ground-truth labels.

Generates a realistic batch of payments, refunds, settlements and bank
transactions, then deliberately injects a controlled mix of anomalies.

Because we *know* the ground truth for every record, the evaluation harness
(Day 3) can measure the reconciliation engine's precision/recall honestly.
That is the single biggest credibility lever for this project: most teams
assert "it works", we can prove it against labelled data.

Run:
    python scripts/generate.py --payments 1000 --seed 42
"""

from __future__ import annotations

import csv
import json
import random
import string
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from backend.config import (
    CURRENCY,
    FEE_RATES,
    GST_RATE,
    SETTLEMENT_DELAY_DAYS,
    to_money,
)
from backend.models import (
    AnomalyType,
    BankTransaction,
    ExpectedResolution,
    Payment,
    Refund,
    Settlement,
)

# --------------------------------------------------------------------------- #
# Static pools
# --------------------------------------------------------------------------- #
_METHOD_WEIGHTS = {"upi": 0.50, "card": 0.25, "netbanking": 0.15, "wallet": 0.10}

_CUSTOMERS = [
    "Aarav Sharma", "Isha Verma", "Vivaan Reddy", "Diya Nair", "Kabir Mehta",
    "Ananya Iyer", "Arjun Rao", "Saanvi Gupta", "Reyansh Joshi", "Myra Kapoor",
    "Aditya Menon", "Kavya Pillai", "Rohan Das", "Anika Bose", "Ved Kulkarni",
    "Zoya Khan", "Dhruv Malhotra", "Sara Sheikh", "Nikhil Chawla", "Tara Sethi",
    "Blue Orbit Traders", "Sunrise Textiles", "Quikmart Retail", "Nimbus Cafe",
    "Peak Fitness LLP", "Aster Pharma", "Green Leaf Foods", "Urban Wheels",
]

_ID_CHARS = string.ascii_letters + string.digits


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def _rid(rng: random.Random, prefix: str, k: int = 14) -> str:
    return prefix + "".join(rng.choices(_ID_CHARS, k=k))


def _utr(rng: random.Random) -> str:
    return "".join(rng.choices(string.digits, k=16))


def _random_amount(rng: random.Random) -> Decimal:
    """Sample a realistic payment amount (mostly small, occasional large)."""
    if rng.random() < 0.08:  # heavy tail: big-ticket payments
        paise = rng.randint(2_500_000, 20_000_000)  # Rs 25k - 2L
    else:
        paise = rng.randint(10_000, 2_500_000)       # Rs 100 - 25k
    return to_money(Decimal(paise) / Decimal(100))


def _clean_narration(rng: random.Random, utr: str) -> str:
    return rng.choice([
        f"RAZORPAY SETTLEMENT {utr}",
        f"NEFT-{utr}-RAZORPAY SOFTWARE PVT",
        f"RZPAY/{utr}/SETTLEMENT",
        f"ACH CR RAZORPAY {utr}",
    ])


def _garble(rng: random.Random, utr: str) -> str:
    """Corrupt a UTR (flip a couple of digits, chunk with spaces).

    Exact-string UTR matching will fail on this; fuzzy narration matching
    combined with amount+date should still recover the link.
    """
    chars = list(utr)
    for _ in range(rng.randint(1, 2)):
        chars[rng.randrange(len(chars))] = rng.choice(string.digits)
    return " ".join("".join(chars[i:i + 4]) for i in range(0, len(chars), 4))


def _unknown_narration(rng: random.Random) -> str:
    name = rng.choice(_CUSTOMERS).upper()
    return rng.choice([
        f"NEFT CR FROM {name}",
        f"IMPS/SELF/{rng.randint(100000, 999999)}",
        f"UPI/{name.split()[0]}/PERSONAL",
        f"CASH DEPOSIT BRANCH {rng.randint(1000, 9999)}",
    ])


# --------------------------------------------------------------------------- #
# Default anomaly plan (counts, tuned for ~1000 payments / ~60 settlements)
# --------------------------------------------------------------------------- #
DEFAULT_ANOMALIES = {
    # settlement / bank level
    "utr_garbled": 8,
    "date_shift": 6,
    "amount_mismatch": 7,
    "missing_bank_credit": 5,
    "refund_not_reflected": 4,
    "ambiguous_pairs": 2,      # each pair = 2 settlements + 2 bank credits
    "unknown_bank_credit": 6,
    # payment level
    "missing_settlement": 12,
    "duplicate_payment": 10,
    "fee_discrepancy": 12,
    "tax_discrepancy": 10,
}


def generate_dataset(
    n_payments: int = 1000,
    seed: int = 42,
    start: date = date(2026, 4, 1),
    days: int = 60,
    anomalies: dict | None = None,
) -> dict:
    """Build the full labelled dataset. Deterministic for a given seed."""
    rng = random.Random(seed)
    plan = {**DEFAULT_ANOMALIES, **(anomalies or {})}

    payments: list[Payment] = []
    refunds: list[Refund] = []
    settlements: list[Settlement] = []
    bank_txns: list[BankTransaction] = []
    gt = {"payments": {}, "settlements": {}, "bank_transactions": {}}

    # ---- 1. Base payments (captured, all clean at this point) -------------- #
    # Only capture in [0, days - T-2) so every payment has time to settle
    # inside the window. Deliberately unsettled payments come later.
    last_capture_day = max(1, days - SETTLEMENT_DELAY_DAYS)
    for _ in range(n_payments):
        method = rng.choices(list(_METHOD_WEIGHTS), weights=list(_METHOD_WEIGHTS.values()), k=1)[0]
        amount = _random_amount(rng)
        fee = to_money(amount * FEE_RATES[method])
        tax = to_money(fee * GST_RATE)
        cap_day = start + timedelta(days=rng.randrange(last_capture_day))
        captured_at = datetime(cap_day.year, cap_day.month, cap_day.day,
                               rng.randint(0, 23), rng.randint(0, 59), rng.randint(0, 59))
        payments.append(Payment(
            payment_id=_rid(rng, "pay_"),
            order_id=_rid(rng, "order_"),
            customer_id=_rid(rng, "cust_", 8),
            customer_name=rng.choice(_CUSTOMERS),
            method=method,
            amount=amount,
            fee=fee,
            tax=tax,
            currency=CURRENCY,
            captured_at=captured_at,
            status="captured",
        ))

    by_id = {p.payment_id: p for p in payments}

    # ---- 2. Reserve payments that will NOT be settled ---------------------- #
    reserved: set[str] = set()

    missing_ids = rng.sample([p.payment_id for p in payments], k=min(plan["missing_settlement"], len(payments)))
    for pid in missing_ids:
        reserved.add(pid)
        gt["payments"][pid] = _pgt(AnomalyType.MISSING_SETTLEMENT, ExpectedResolution.EXCEPTION, None)

    # Duplicates: clone an existing payment (new id, same order/amount) — a double charge.
    dup_sources = rng.sample([p for p in payments if p.payment_id not in reserved],
                             k=min(plan["duplicate_payment"], len(payments)))
    for src in dup_sources:
        dup = Payment(
            payment_id=_rid(rng, "pay_"), order_id=src.order_id, customer_id=src.customer_id,
            customer_name=src.customer_name, method=src.method, amount=src.amount,
            fee=src.fee, tax=src.tax, currency=src.currency,
            captured_at=src.captured_at + timedelta(minutes=rng.randint(1, 90)), status="captured",
        )
        payments.append(dup)
        by_id[dup.payment_id] = dup
        reserved.add(dup.payment_id)
        gt["payments"][dup.payment_id] = _pgt(AnomalyType.DUPLICATE_PAYMENT, ExpectedResolution.EXCEPTION, None)

    # ---- 3. Regular refunds on ~6% of settleable payments ------------------ #
    refund_by_payment: dict[str, Decimal] = {}
    settleable = [p for p in payments if p.payment_id not in reserved]
    for p in rng.sample(settleable, k=max(1, int(0.06 * len(settleable)))):
        full = rng.random() < 0.5
        amt = p.amount if full else to_money(p.amount * Decimal(str(rng.uniform(0.2, 0.8))))
        refunds.append(Refund(
            refund_id=_rid(rng, "rfnd_"), payment_id=p.payment_id, amount=amt,
            created_at=p.captured_at + timedelta(days=rng.randint(0, 1)), status="processed",
        ))
        refund_by_payment[p.payment_id] = amt
        p.status = "refunded" if full else "partially_refunded"

    # ---- 4. Payment-level fee / tax corruption (flows into settlement sums) - #
    corrupt_pool = [p for p in settleable]
    rng.shuffle(corrupt_pool)
    for p in corrupt_pool[:plan["fee_discrepancy"]]:
        p.fee = to_money(p.fee * Decimal(str(rng.uniform(1.5, 3.0))))  # over-charged fee
        gt["payments"][p.payment_id] = _pgt(AnomalyType.FEE_DISCREPANCY, ExpectedResolution.EXCEPTION, "pending")
    for p in corrupt_pool[plan["fee_discrepancy"]:plan["fee_discrepancy"] + plan["tax_discrepancy"]]:
        p.tax = to_money(p.tax * Decimal(str(rng.uniform(1.5, 3.0))) + Decimal("1.00"))
        gt["payments"][p.payment_id] = _pgt(AnomalyType.TAX_DISCREPANCY, ExpectedResolution.EXCEPTION, "pending")

    # ---- 5. Build settlements (one per settlement-date bucket) ------------- #
    buckets: dict[date, list[Payment]] = {}
    for p in settleable:
        sdate = p.captured_at.date() + timedelta(days=SETTLEMENT_DELAY_DAYS)
        buckets.setdefault(sdate, []).append(p)

    sid_to_settlement: dict[str, Settlement] = {}
    for sdate in sorted(buckets):
        group = buckets[sdate]
        gross = to_money(sum((p.amount for p in group), Decimal("0")))
        fee = to_money(sum((p.fee for p in group), Decimal("0")))
        tax = to_money(sum((p.tax for p in group), Decimal("0")))
        refund_amt = to_money(sum((refund_by_payment.get(p.payment_id, Decimal("0")) for p in group), Decimal("0")))
        adjustment = Decimal("0.00")
        net = to_money(gross - fee - tax - refund_amt + adjustment)
        s = Settlement(
            settlement_id=_rid(rng, "setl_"), settlement_date=sdate, gross_amount=gross,
            fee=fee, tax=tax, refund_amount=refund_amt, adjustment=adjustment, net_amount=net,
            utr=_utr(rng), status="processed", payment_ids=[p.payment_id for p in group],
        )
        settlements.append(s)
        sid_to_settlement[s.settlement_id] = s
        # ground truth: clean settlement + its settled payments
        gt["settlements"][s.settlement_id] = _sgt(None, net, AnomalyType.CLEAN, ExpectedResolution.AUTO_MATCH)
        for p in group:
            gt["payments"].setdefault(p.payment_id,
                                      _pgt(AnomalyType.CLEAN, ExpectedResolution.AUTO_MATCH, s.settlement_id))
            gt["payments"][p.payment_id]["settlement_id"] = s.settlement_id

    # ---- 6. Build clean bank credits (one per settlement) ------------------ #
    sid_to_bank: dict[str, BankTransaction] = {}
    for s in settlements:
        b = BankTransaction(
            transaction_id=_rid(rng, "bank_"), txn_date=s.settlement_date,
            narration=_clean_narration(rng, s.utr), credit=s.net_amount, debit=Decimal("0.00"),
            utr=s.utr, balance=Decimal("0.00"),  # balance filled in later
        )
        bank_txns.append(b)
        sid_to_bank[s.settlement_id] = b
        gt["settlements"][s.settlement_id]["true_bank_txn_id"] = b.transaction_id
        gt["bank_transactions"][b.transaction_id] = _bgt(s.settlement_id, AnomalyType.CLEAN, ExpectedResolution.AUTO_MATCH)

    # ---- 7. Settlement / bank-level anomaly injection ---------------------- #
    clean_sids = [s.settlement_id for s in settlements
                  if gt["settlements"][s.settlement_id]["anomaly_type"] == AnomalyType.CLEAN.value]
    rng.shuffle(clean_sids)

    def _take(n: int) -> list[str]:
        taken, out = 0, []
        while taken < n and clean_sids:
            out.append(clean_sids.pop())
            taken += 1
        return out

    # 7a. UTR garbled — still auto-matchable via fuzzy + amount/date
    for sid in _take(plan["utr_garbled"]):
        b = sid_to_bank[sid]
        b.narration = f"RZP STLMNT {_garble(rng, sid_to_settlement[sid].utr)}"
        b.utr = None
        _mark_s(gt, sid, AnomalyType.UTR_GARBLED, ExpectedResolution.AUTO_MATCH, "UTR obscured in narration")
        _mark_b(gt, b.transaction_id, AnomalyType.UTR_GARBLED, ExpectedResolution.AUTO_MATCH)

    # 7b. Date shift within tolerance — auto-matchable via date window
    for sid in _take(plan["date_shift"]):
        b = sid_to_bank[sid]
        b.txn_date = b.txn_date + timedelta(days=rng.randint(1, 3))
        _mark_s(gt, sid, AnomalyType.DATE_SHIFT, ExpectedResolution.AUTO_MATCH, "bank credit posted late")
        _mark_b(gt, b.transaction_id, AnomalyType.DATE_SHIFT, ExpectedResolution.AUTO_MATCH)

    # 7c. Amount mismatch — unexplained delta, must be raised as an exception
    for sid in _take(plan["amount_mismatch"]):
        b = sid_to_bank[sid]
        delta = to_money(Decimal(rng.randint(50_000, 500_000)) / Decimal(100))
        b.credit = to_money(b.credit - delta) if rng.random() < 0.7 else to_money(b.credit + delta)
        _mark_s(gt, sid, AnomalyType.AMOUNT_MISMATCH, ExpectedResolution.EXCEPTION, "bank credit != net")
        _mark_b(gt, b.transaction_id, AnomalyType.AMOUNT_MISMATCH, ExpectedResolution.EXCEPTION)

    # 7d. Missing bank credit — settlement never hit the bank
    for sid in _take(plan["missing_bank_credit"]):
        b = sid_to_bank[sid]
        bank_txns.remove(b)
        gt["bank_transactions"].pop(b.transaction_id, None)
        _mark_s(gt, sid, AnomalyType.MISSING_BANK_CREDIT, ExpectedResolution.EXCEPTION, "no matching bank credit")
        gt["settlements"][sid]["true_bank_txn_id"] = None

    # 7e. Refund not reflected — a refund exists but was never deducted
    for sid in _take(plan["refund_not_reflected"]):
        s = sid_to_settlement[sid]
        victim = by_id[rng.choice(s.payment_ids)]
        amt = to_money(victim.amount * Decimal(str(rng.uniform(0.3, 0.7))))
        refunds.append(Refund(
            refund_id=_rid(rng, "rfnd_"), payment_id=victim.payment_id, amount=amt,
            created_at=datetime.combine(s.settlement_date, datetime.min.time()), status="processed",
        ))
        victim.status = "partially_refunded"
        _mark_s(gt, sid, AnomalyType.REFUND_NOT_REFLECTED, ExpectedResolution.EXCEPTION,
                "refund present but not deducted from settlement")

    # 7f. Ambiguous pairs — identical amount + date, no UTR -> cannot prove which
    for _ in range(plan["ambiguous_pairs"]):
        if len(clean_sids) < 2:
            break
        a, c = sid_to_settlement[clean_sids.pop()], sid_to_settlement[clean_sids.pop()]
        ba, bc = sid_to_bank[a.settlement_id], sid_to_bank[c.settlement_id]
        # make c's net equal a's via adjustment (keeps net = gross-fee-tax-refund+adj)
        c.adjustment = to_money(c.adjustment + (a.net_amount - c.net_amount))
        c.net_amount = a.net_amount
        c.settlement_date = a.settlement_date
        for s_, b_ in ((a, ba), (c, bc)):
            b_.credit = a.net_amount
            b_.txn_date = a.settlement_date
            b_.utr = None
            b_.narration = "NEFT CR RAZORPAY SETTLEMENT"
            _mark_s(gt, s_.settlement_id, AnomalyType.AMBIGUOUS_MATCH, ExpectedResolution.ESCALATE,
                    "two settlements share amount+date with no UTR")
            _mark_b(gt, b_.transaction_id, AnomalyType.AMBIGUOUS_MATCH, ExpectedResolution.ESCALATE)

    # 7g. Unknown bank credits — money in with no settlement behind it
    all_dates = [s.settlement_date for s in settlements] or [start]
    for _ in range(plan["unknown_bank_credit"]):
        b = BankTransaction(
            transaction_id=_rid(rng, "bank_"), txn_date=rng.choice(all_dates),
            narration=_unknown_narration(rng), credit=_random_amount(rng), debit=Decimal("0.00"),
            utr=(_utr(rng) if rng.random() < 0.5 else None), balance=Decimal("0.00"),
        )
        bank_txns.append(b)
        gt["bank_transactions"][b.transaction_id] = _bgt(None, AnomalyType.UNKNOWN_BANK_CREDIT, ExpectedResolution.EXCEPTION)

    # ---- 8. Running bank balance (chronological) --------------------------- #
    opening = Decimal("100000.00")
    bal = opening
    for b in sorted(bank_txns, key=lambda x: (x.txn_date, x.transaction_id)):
        bal = to_money(bal + b.credit - b.debit)
        b.balance = bal

    # ---- 9. Ground-truth meta + summary ------------------------------------ #
    summary: dict[str, int] = {}
    for section in ("payments", "settlements", "bank_transactions"):
        for rec in gt[section].values():
            summary[rec["anomaly_type"]] = summary.get(rec["anomaly_type"], 0) + 1
    gt["meta"] = {
        "seed": seed, "n_payments_requested": n_payments,
        "counts": {
            "payments": len(payments), "refunds": len(refunds),
            "settlements": len(settlements), "bank_transactions": len(bank_txns),
        },
    }
    gt["summary"] = dict(sorted(summary.items()))

    return {
        "payments": payments, "refunds": refunds, "settlements": settlements,
        "bank_transactions": bank_txns, "ground_truth": gt,
    }


# --------------------------------------------------------------------------- #
# Ground-truth record builders (small, keep the main flow readable)
# --------------------------------------------------------------------------- #
def _pgt(anom: AnomalyType, res: ExpectedResolution, sid):
    return {"anomaly_type": anom.value, "expected_resolution": res.value, "settlement_id": sid}


def _sgt(bank_id, net: Decimal, anom: AnomalyType, res: ExpectedResolution):
    return {"true_bank_txn_id": bank_id, "expected_net": str(net),
            "anomaly_type": anom.value, "expected_resolution": res.value, "note": ""}


def _bgt(sid, anom: AnomalyType, res: ExpectedResolution):
    return {"true_settlement_id": sid, "anomaly_type": anom.value, "expected_resolution": res.value}


def _mark_s(gt, sid, anom: AnomalyType, res: ExpectedResolution, note: str = ""):
    rec = gt["settlements"][sid]
    rec["anomaly_type"], rec["expected_resolution"], rec["note"] = anom.value, res.value, note


def _mark_b(gt, bid, anom: AnomalyType, res: ExpectedResolution):
    rec = gt["bank_transactions"][bid]
    rec["anomaly_type"], rec["expected_resolution"] = anom.value, res.value


# --------------------------------------------------------------------------- #
# Writers
# --------------------------------------------------------------------------- #
def _w(path: Path, header: list[str], rows: list[list]):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def write_dataset(dataset: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    _w(out_dir / "payments.csv",
       ["payment_id", "order_id", "customer_id", "customer_name", "method",
        "amount", "fee", "tax", "currency", "captured_at", "status"],
       [[p.payment_id, p.order_id, p.customer_id, p.customer_name, p.method,
         str(p.amount), str(p.fee), str(p.tax), p.currency,
         p.captured_at.isoformat(), p.status] for p in dataset["payments"]])

    _w(out_dir / "refunds.csv",
       ["refund_id", "payment_id", "amount", "created_at", "status"],
       [[r.refund_id, r.payment_id, str(r.amount), r.created_at.isoformat(), r.status]
        for r in dataset["refunds"]])

    _w(out_dir / "settlements.csv",
       ["settlement_id", "settlement_date", "gross_amount", "fee", "tax",
        "refund_amount", "adjustment", "net_amount", "utr", "status", "payment_ids"],
       [[s.settlement_id, s.settlement_date.isoformat(), str(s.gross_amount), str(s.fee),
         str(s.tax), str(s.refund_amount), str(s.adjustment), str(s.net_amount),
         s.utr, s.status, "|".join(s.payment_ids)] for s in dataset["settlements"]])

    _w(out_dir / "bank_transactions.csv",
       ["transaction_id", "txn_date", "narration", "credit", "debit", "utr", "balance"],
       [[b.transaction_id, b.txn_date.isoformat(), b.narration, str(b.credit),
         str(b.debit), (b.utr or ""), str(b.balance)] for b in dataset["bank_transactions"]])

    with (out_dir / "ground_truth.json").open("w", encoding="utf-8") as f:
        json.dump(dataset["ground_truth"], f, indent=2)
