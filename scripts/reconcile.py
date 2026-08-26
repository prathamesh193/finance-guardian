"""CLI: run the deterministic reconciliation engine over a generated dataset.

    python scripts/reconcile.py                 # uses ./data
    python scripts/reconcile.py --data ./data --json out.json

Prints an operational summary (match rate, how work was routed, throughput) and,
if ground_truth.json is present, a quick correctness preview. The rigorous
precision/recall harness lands in Day 3 (scripts/evaluate.py).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import DATA_DIR  # noqa: E402
from backend.reconciliation import load_dataset, reconcile  # noqa: E402
from backend.reconciliation.normalize import fuzzy_backend  # noqa: E402
from backend.reconciliation.results import RecordType, Resolution  # noqa: E402


def _fmt_table(title: str, rows: dict) -> str:
    width = max((len(k) for k in rows), default=0)
    lines = [f"  {title}"]
    for k, v in rows.items():
        lines.append(f"    {k.ljust(width)}  {v}")
    return "\n".join(lines)


def _ground_truth_preview(dataset, report) -> str:
    """Quick agreement check vs ground truth (full metrics come in Day 3)."""
    gt = dataset.ground_truth
    if not gt:
        return ""
    section = {
        RecordType.SETTLEMENT.value: "settlements",
        RecordType.BANK_TRANSACTION.value: "bank_transactions",
        RecordType.PAYMENT.value: "payments",
    }
    total = correct_res = correct_anom = 0
    for r in report.results:
        rec = gt.get(section[r.record_type], {}).get(r.record_id)
        if not rec:
            continue
        total += 1
        if r.resolution == rec["expected_resolution"]:
            correct_res += 1
        if r.anomaly == rec["anomaly_type"]:
            correct_anom += 1
    if not total:
        return ""
    return (
        "\n  Ground-truth preview (see Day-3 EVALUATION.md for full metrics)\n"
        f"    resolution agreement   {correct_res}/{total}  ({100*correct_res/total:.1f}%)\n"
        f"    anomaly-type agreement {correct_anom}/{total}  ({100*correct_anom/total:.1f}%)"
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="Run the Finance Guardian reconciliation engine.")
    ap.add_argument("--data", type=Path, default=DATA_DIR, help="dataset directory")
    ap.add_argument("--json", type=Path, default=None, help="write the full report to this JSON file")
    ap.add_argument("--show", type=int, default=8, help="how many example exceptions to print")
    args = ap.parse_args()

    dataset = load_dataset(args.data, with_ground_truth=True)
    report = reconcile(dataset)
    s = report.summary()

    print("\n  Finance Guardian — reconciliation run")
    print("  " + "-" * 44)
    print(f"    fuzzy backend      {fuzzy_backend()}")
    print(f"    records processed  {s['records_processed']}")
    print(f"    duration           {s['duration_seconds']}s  ({s['throughput_per_sec']}/s)")
    print(f"    settlement match   {s['settlements_auto_matched']}/{s['settlements_total']} "
          f"({s['settlement_match_rate']}%)")
    print()
    print(_fmt_table("By resolution:", s["by_resolution"]))
    print()
    print(_fmt_table("By tier (routing):", s["by_tier"]))
    print()
    print(_fmt_table("By anomaly:", s["by_anomaly"]))

    exceptions = [r for r in report.results
                  if r.resolution in (Resolution.EXCEPTION.value, Resolution.ESCALATE.value)]
    if exceptions and args.show:
        print(f"\n  Example exceptions ({min(args.show, len(exceptions))} of {len(exceptions)}):")
        for r in exceptions[: args.show]:
            reason = r.reasons[0] if r.reasons else ""
            print(f"    [{r.resolution:9}] {r.record_type}/{r.anomaly}: {reason}")

    preview = _ground_truth_preview(dataset, report)
    if preview:
        print(preview)

    if args.json:
        args.json.write_text(json.dumps(report.as_dict(), indent=2), encoding="utf-8")
        print(f"\n  Full report written to {args.json}")
    print()


if __name__ == "__main__":
    main()
