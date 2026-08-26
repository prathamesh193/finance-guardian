"""CLI: generate the synthetic finance dataset.

    python scripts/generate.py                 # 1000 payments, seed 42
    python scripts/generate.py --payments 500 --seed 7 --out data
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

# Make `backend` importable when run as `python scripts/generate.py`.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import DATA_DIR  # noqa: E402
from backend.data_generation.generator import generate_dataset, write_dataset  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic finance data with ground truth.")
    parser.add_argument("--payments", type=int, default=1000, help="number of base payments")
    parser.add_argument("--seed", type=int, default=42, help="RNG seed (reproducibility)")
    parser.add_argument("--days", type=int, default=60, help="date span in days")
    parser.add_argument("--start", type=str, default="2026-04-01", help="start date YYYY-MM-DD")
    parser.add_argument("--out", type=str, default=str(DATA_DIR), help="output directory")
    args = parser.parse_args()

    out_dir = Path(args.out)
    dataset = generate_dataset(
        n_payments=args.payments,
        seed=args.seed,
        start=date.fromisoformat(args.start),
        days=args.days,
    )
    write_dataset(dataset, out_dir)

    gt = dataset["ground_truth"]
    counts = gt["meta"]["counts"]
    print("\n  Finance Guardian — dataset generated")
    print("  " + "-" * 44)
    print(f"  payments           {counts['payments']:>6}")
    print(f"  refunds            {counts['refunds']:>6}")
    print(f"  settlements        {counts['settlements']:>6}")
    print(f"  bank transactions  {counts['bank_transactions']:>6}")
    print("\n  Ground-truth anomaly mix (records by label):")
    for label, n in gt["summary"].items():
        print(f"    {label:<22} {n:>5}")
    print(f"\n  Written to: {out_dir.resolve()}")
    print("  Files: payments.csv, refunds.csv, settlements.csv, bank_transactions.csv, ground_truth.json\n")


if __name__ == "__main__":
    main()
