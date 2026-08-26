"""Load the generated CSVs back into typed domain objects.

The generator writes strings; the engine needs ``Decimal`` money and real
``date``/``datetime`` values. This module is the single boundary where that
parsing happens, so every downstream component can assume clean, typed inputs.
"""

from __future__ import annotations

import csv
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from backend.config import DATA_DIR, to_money
from backend.models import BankTransaction, Payment, Refund, Settlement


def _d(value: str) -> Decimal:
    return to_money(value or "0")


def _date(value: str) -> date:
    return date.fromisoformat(value)


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def load_payments(path: Path) -> list[Payment]:
    with path.open(newline="", encoding="utf-8") as f:
        return [
            Payment(
                payment_id=r["payment_id"],
                order_id=r["order_id"],
                customer_id=r["customer_id"],
                customer_name=r["customer_name"],
                method=r["method"],
                amount=_d(r["amount"]),
                fee=_d(r["fee"]),
                tax=_d(r["tax"]),
                currency=r["currency"],
                captured_at=_dt(r["captured_at"]),
                status=r["status"],
            )
            for r in csv.DictReader(f)
        ]


def load_refunds(path: Path) -> list[Refund]:
    with path.open(newline="", encoding="utf-8") as f:
        return [
            Refund(
                refund_id=r["refund_id"],
                payment_id=r["payment_id"],
                amount=_d(r["amount"]),
                created_at=_dt(r["created_at"]),
                status=r["status"],
            )
            for r in csv.DictReader(f)
        ]


def load_settlements(path: Path) -> list[Settlement]:
    with path.open(newline="", encoding="utf-8") as f:
        out: list[Settlement] = []
        for r in csv.DictReader(f):
            out.append(
                Settlement(
                    settlement_id=r["settlement_id"],
                    settlement_date=_date(r["settlement_date"]),
                    gross_amount=_d(r["gross_amount"]),
                    fee=_d(r["fee"]),
                    tax=_d(r["tax"]),
                    refund_amount=_d(r["refund_amount"]),
                    adjustment=_d(r["adjustment"]),
                    net_amount=_d(r["net_amount"]),
                    utr=r["utr"],
                    status=r["status"],
                    payment_ids=[p for p in r["payment_ids"].split("|") if p],
                )
            )
        return out


def load_bank_transactions(path: Path) -> list[BankTransaction]:
    with path.open(newline="", encoding="utf-8") as f:
        return [
            BankTransaction(
                transaction_id=r["transaction_id"],
                txn_date=_date(r["txn_date"]),
                narration=r["narration"],
                credit=_d(r["credit"]),
                debit=_d(r["debit"]),
                utr=(r["utr"] or None),
                balance=_d(r["balance"]),
            )
            for r in csv.DictReader(f)
        ]


class Dataset:
    """A loaded dataset plus a few precomputed indexes the engine reuses."""

    def __init__(
        self,
        payments: list[Payment],
        refunds: list[Refund],
        settlements: list[Settlement],
        bank_transactions: list[BankTransaction],
        ground_truth: dict | None = None,
    ) -> None:
        self.payments = payments
        self.refunds = refunds
        self.settlements = settlements
        self.bank_transactions = bank_transactions
        self.ground_truth = ground_truth or {}

        # indexes
        self.payment_by_id = {p.payment_id: p for p in payments}
        self.settlement_by_id = {s.settlement_id: s for s in settlements}
        self.bank_by_id = {b.transaction_id: b for b in bank_transactions}

        self.refunds_by_payment: dict[str, list[Refund]] = {}
        for r in refunds:
            self.refunds_by_payment.setdefault(r.payment_id, []).append(r)

    @property
    def counts(self) -> dict:
        return {
            "payments": len(self.payments),
            "refunds": len(self.refunds),
            "settlements": len(self.settlements),
            "bank_transactions": len(self.bank_transactions),
        }


def load_dataset(data_dir: Path | None = None, with_ground_truth: bool = False) -> Dataset:
    """Load all four record types (and optionally ground truth) from ``data_dir``."""
    data_dir = data_dir or DATA_DIR
    gt = None
    if with_ground_truth:
        gt_path = data_dir / "ground_truth.json"
        if gt_path.exists():
            gt = json.loads(gt_path.read_text(encoding="utf-8"))
    return Dataset(
        payments=load_payments(data_dir / "payments.csv"),
        refunds=load_refunds(data_dir / "refunds.csv"),
        settlements=load_settlements(data_dir / "settlements.csv"),
        bank_transactions=load_bank_transactions(data_dir / "bank_transactions.csv"),
        ground_truth=gt,
    )
