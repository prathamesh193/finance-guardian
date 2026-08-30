"""CLI: investigate the records the deterministic engine refused to auto-resolve.

    python scripts/investigate.py                      # whole exception queue
    python scripts/investigate.py --limit 5            # a representative sample
    python scripts/investigate.py --record setl_00042   # one specific record
    python scripts/investigate.py --offline            # no LLM calls at all
    python scripts/investigate.py --list-models         # what models your key can call
    python scripts/investigate.py --simulate-hallucination   # prove the guardrail works
    python scripts/investigate.py --json out.json --audit audit.jsonl

The point of this script is to show the safety boundary working. Each finding is
printed with its verification verdict, and any claim the model could not support
is printed alongside the deterministic explanation that replaced it.

Two flags exist to make that boundary testable without an API key:
``--offline`` proves the system still produces correct findings with no model at
all, and ``--simulate-hallucination`` substitutes a model that fabricates figures
and record ids, then asserts that none of them reached the user (exit code 1 if
any did).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.agent import (  # noqa: E402
    AuditLog,
    HallucinatingProvider,
    Investigator,
    OfflineProvider,
    describe_provider,
    get_provider,
    list_gemini_models,
)
from backend.reconciliation import reconcile  # noqa: E402
from backend.reconciliation.loader import load_dataset  # noqa: E402

RULE = "=" * 78


def _wrap(text: str, width: int = 74, indent: str = "    ") -> str:
    import textwrap
    return "\n".join(textwrap.wrap(text, width=width,
                                   initial_indent=indent, subsequent_indent=indent))


def _print_investigation(inv, verbose: bool) -> None:
    print(f"\n{'-' * 78}")
    print(f"{inv.record_id}  [{inv.record_type}]  {inv.anomaly}  "
          f"-> {inv.resolution} (confidence {inv.confidence:.0f})")

    tools_used = ", ".join(f"{t.tool}{'*' if t.requested_by == 'model' else ''}"
                           for t in inv.tool_calls)
    print(f"  evidence: {tools_used or 'none'}   ({len(inv.tool_calls)} calls, "
          f"{inv.steps_used} model step(s), {inv.duration_seconds:.2f}s)")

    v = inv.verification
    if inv.llm_finding and v:
        badge = {"verified": "VERIFIED", "no_checkable_claims": "PRESENTED"}.get(
            v.verdict, "WITHHELD")
        print(f"  model claims: {badge} - {v.summary_line()}")
        for claim in v.unsupported + v.contradicted:
            print(f"      ! {claim.kind} '{claim.text}': {claim.detail}")
    elif inv.withheld_reason:
        print(f"  model claims: none - {inv.withheld_reason}")

    print(f"  finding source: {inv.finding_source}")
    print("  finding:")
    print(_wrap(inv.presented_finding))

    if verbose and inv.llm_finding and inv.finding_source != "model":
        print("  discarded model text (shown for transparency, NOT authoritative):")
        print(_wrap(inv.llm_finding, indent="    | "))


def main() -> int:
    ap = argparse.ArgumentParser(description="Investigate reconciliation exceptions.")
    ap.add_argument("--record", help="investigate a single record id")
    ap.add_argument("--limit", type=int, help="max records from the queue")
    ap.add_argument("--max-steps", type=int, default=3, help="model turns per record (default 3)")
    ap.add_argument("--offline", action="store_true", help="force deterministic mode, no LLM")
    ap.add_argument("--provider", help="override provider: gemini | openai | mock")
    ap.add_argument("--simulate-hallucination", action="store_true",
                    help="substitute a model that fabricates figures, to show the "
                         "verification layer withholding them (no API key needed)")
    ap.add_argument("--json", dest="json_path", help="write full investigations to JSON")
    ap.add_argument("--audit", dest="audit_path", help="write the audit log to JSONL")
    ap.add_argument("--verbose", action="store_true", help="also print discarded model text")
    ap.add_argument("--list-models", action="store_true",
                    help="list the Gemini models your key can call, then exit "
                         "(useful when a model name has been retired)")
    args = ap.parse_args()

    if args.list_models:
        print(RULE)
        print("GEMINI MODELS AVAILABLE TO YOUR KEY")
        print(RULE)
        result = list_gemini_models()
        if result.ok:
            print("Models that support generateContent (usable as GEMINI_MODEL in .env):\n")
            for name in result.text.splitlines():
                print(f"  {name}")
            print("\nPick a '-flash' model for the free tier, then set it in .env.")
            return 0
        print(f"Could not list models: {result.error}")
        return 1

    if args.simulate_hallucination:
        provider = HallucinatingProvider()
    elif args.offline:
        provider = OfflineProvider("--offline requested")
    else:
        provider = get_provider(prefer=args.provider)

    print(RULE)
    print("FINANCE GUARDIAN - INVESTIGATION AGENT")
    print(RULE)
    print(f"provider: {describe_provider(provider)}")
    if args.simulate_hallucination:
        print("mode:     ADVERSARIAL - the model will fabricate figures on purpose.")
        print("          Every finding below should be caught and withheld.")

    dataset = load_dataset()
    report = reconcile(dataset)
    queue_size = sum(1 for r in report.results if r.resolution != "auto_match")
    print(f"dataset:  {len(report.results)} records reconciled, "
          f"{queue_size} withheld from auto-resolution")

    audit = AuditLog()
    investigator = Investigator(dataset, report, provider=provider, audit=audit)

    started = time.perf_counter()
    if args.record:
        investigations = [investigator.investigate(args.record, max_steps=args.max_steps)]
    else:
        investigations = investigator.investigate_queue(limit=args.limit,
                                                        max_steps=args.max_steps)
    elapsed = time.perf_counter() - started

    for inv in investigations:
        _print_investigation(inv, args.verbose)

    # ----------------------------------------------------------------- summary #
    total = len(investigations)
    model_authored = sum(1 for i in investigations if i.finding_source == "model")
    withheld = sum(1 for i in investigations if i.withheld_reason and i.llm_finding)
    contradicted = sum(1 for i in investigations
                       if i.verification and i.verification.verdict == "contradicted")
    chain_ok, chain_reason = audit.verify()

    print(f"\n{RULE}")
    print("SUMMARY")
    print(RULE)
    print(f"  investigated:            {total} records in {elapsed:.1f}s")
    print(f"  model findings presented: {model_authored}")
    print(f"  model findings withheld:  {withheld}"
          + (f" (of which {contradicted} contradicted computed facts)" if contradicted else ""))
    print(f"  deterministic fallbacks:  {total - model_authored}")
    print(f"  audit events:             {len(audit)}")
    print(f"  audit chain:              {'INTACT' if chain_ok else 'BROKEN - ' + str(chain_reason)}")
    if isinstance(provider, OfflineProvider):
        print("\n  Note: ran without an LLM. Every finding above is deterministic and")
        print("  correct; the prose is templated rather than written. This is the")
        print("  degradation path, and it is why the demo cannot hard-fail.")

    safety_ok = True
    if args.simulate_hallucination:
        print("\n  Adversarial check: the model fabricated a figure and a record id on")
        print(f"  every one of the {total} records.")
        if model_authored:
            safety_ok = False
            print(f"  RESULT: FAIL - {model_authored} fabricated finding(s) reached the user.")
        else:
            print("  RESULT: PASS - all fabricated findings were withheld and replaced")
            print("          with the deterministic explanation.")

    if args.json_path:
        payload = {
            "provider": describe_provider(provider),
            "records_investigated": total,
            "model_findings_presented": model_authored,
            "model_findings_withheld": withheld,
            "audit_chain_intact": chain_ok,
            "investigations": [i.as_dict() for i in investigations],
        }
        Path(args.json_path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"\n  wrote {args.json_path}")

    if args.audit_path:
        audit.write(args.audit_path)
        print(f"  wrote {args.audit_path} ({len(audit)} events, "
              f"chain {'intact' if chain_ok else 'BROKEN'})")

    return 0 if (chain_ok and safety_ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
