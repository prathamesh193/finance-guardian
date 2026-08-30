# 🛡️ Finance Guardian

**An autonomous finance controller that reconciles payments, settlements and bank credits, verifies its own arithmetic, investigates discrepancies with an AI agent, and escalates only what it cannot prove.**

> Built for the **Razorpay AI Buildathon 2026 — Track 04: AI Finance Controller** ("run the books and the cash position").

---

## The problem

A merchant's money moves through many systems — orders, payments, refunds, fees, taxes, settlements, and finally the bank. A finance team spends hours every close asking one question: **did everything actually reconcile?** As AI agents start *doing* finance work (bookkeeping, payouts, categorisation), the bottleneck shifts from doing the work to **proving the work is correct**.

Finance Guardian is that control layer. It doesn't just match rows — it behaves like a finance controller: it reconciles what it can with high confidence, investigates what looks wrong, and refuses to auto-resolve anything it cannot prove, handing those cases to a human with the evidence attached.

## What it does (MVP)

It closes **one finance-operations loop end to end** — `payments → settlements → bank credits` — and reports honest, measured results on a batch of 1,000+ synthetic records:

- **Reconciles** each settlement to its bank credit and verifies the money math (`net = gross − fee − tax − refund + adjustment`).
- **Scores every decision** with a confidence level and routes it: auto-resolve, AI-verify, human-review, or unresolved.
- **Investigates discrepancies** with an AI agent that calls deterministic tools to answer questions like *"why was today's settlement ₹44,170 short?"* and returns an evidence-backed breakdown.
- **Surfaces honest exceptions** — duplicates, missing settlements, unexplained amounts, tax/fee discrepancies, ambiguous matches — each with a reason.
- **Logs an audit trail** for every action, and **measures itself** (precision, recall, match rate, throughput) against known ground truth.

## Architecture

```text
        payments   settlements   bank txns   refunds
             └───────────┬───────────┘
                         ▼
                  Normalization
                         ▼
              Deterministic Reconciliation Engine
              (exact + tolerant matching, arithmetic verification)
                         ▼
                 Confidence scoring
          ┌──────────────┼───────────────┐
          ▼              ▼                ▼
      auto-match   ambiguous tail (~5–10%)   exception
          │              ▼                    │
          │        AI Investigation Agent     │
          │     (LLM plans; tools do the      │
          │      deterministic work)          │
          │              ▼                    │
          │        Verification layer         │
          │     (code confirms every claim)   │
          └──────────────┼────────────────────┘
                         ▼
              Audit trail  +  Evaluation metrics
```

### Design principles

1. **AI is the investigator, not the source of truth.** All arithmetic, matching rules and final checks are deterministic Python. The LLM chooses *which* tools to call and explains findings — it never decides a match by itself.
2. **The LLM only touches the ambiguous tail (~5–10%).** The deterministic engine handles the easy 90%+. This keeps the system fast and cheap, and means **the core works with zero LLM calls** — the demo never hard-fails if an API is down.
3. **Ground truth = honest metrics.** Because we generate the data, we know the correct answer for every record, so we can report real precision/recall instead of asserting "it works".
4. **Bounded autonomy + human-in-the-loop.** In finance a wrong auto-match is worse than an escalation, so the system optimises for **precision** and escalates anything it can't prove.
5. **Everything is auditable.** Each decision records its evidence, confidence, and action.

## Tech stack

| Layer | Choice |
|---|---|
| Reconciliation core | Python stdlib (Decimal money; `rapidfuzz` for fuzzy matching if installed, else `difflib`) |
| API | FastAPI |
| AI agent | Provider-agnostic (Google Gemini by default) |
| Frontend | React + Vite + Tailwind + Recharts |
| Storage | SQLite (Postgres-ready) |

## Repository structure

```text
finance-guardian/
├── backend/
│   ├── config.py                 # money helpers, fee/tax rates, policy thresholds
│   ├── models.py                 # domain models + ground-truth label enums
│   ├── data_generation/
│   │   └── generator.py          # seeded synthetic data + injected anomalies
│   ├── reconciliation/           # the deterministic engine (no LLM)
│   │   ├── loader.py             # CSVs -> typed domain objects
│   │   ├── normalize.py          # UTR / narration cleanup + fuzzy fallback
│   │   ├── matcher.py            # settlement <-> bank matching (UTR, then amount+date)
│   │   ├── verifier.py           # arithmetic + refund + bank-amount checks
│   │   ├── engine.py             # orchestration + record classification
│   │   └── results.py            # result/report types, tiers, JSON export
│   ├── evaluation/               # measures the engine against ground truth
│   │   ├── metrics.py            # precision/recall/F1 + cost-weighted safety metrics
│   │   └── harness.py            # per-class scoring, seed sweeps, stress & sensitivity
│   └── agent/                    # the AI investigator (only touches the flagged tail)
│       ├── tools.py              # 14 read-only deterministic tools the model may call
│       ├── provider.py           # Gemini / OpenAI / mock / offline, stdlib-only
│       ├── investigator.py       # evidence plan -> bounded tool loop -> verification
│       ├── verification.py       # extracts every claim and checks it against facts
│       ├── chat.py               # grounded Q&A over one record (same verification gate)
│       └── audit.py              # hash-chained, tamper-evident event log
├── scripts/
│   ├── generate.py               # CLI: build the dataset
│   ├── reconcile.py              # CLI: run the engine, print the summary
│   ├── evaluate.py               # CLI: score everything, regenerate EVALUATION.md
│   └── investigate.py            # CLI: investigate the exception queue
├── tests/
│   ├── test_generator.py         # determinism + ground-truth integrity
│   ├── test_reconciliation.py    # per-anomaly contract + full-dataset agreement
│   ├── test_evaluation.py        # metric math + proof the scorer can detect failure
│   └── test_agent.py             # tool correctness, audit tamper-evidence, and a
│                                 #   hallucinating model that must be caught
│   └── test_chat.py              # grounded chat answers + a fabricated chat reply
│                                 #   that must be withheld and fall back to truth
├── data/                         # generated CSVs + ground_truth.json (git-ignored)
├── EVALUATION.md                 # auto-generated metrics report
├── requirements.txt
└── .env.example
```

## Getting started

**Prerequisites:** Python 3.8+ (the reconciliation core, data generator, and investigation agent are pure stdlib — no third-party packages required), and Node.js LTS for the dashboard added in Day 5.

```bash
# 1. clone, then create a virtual environment
python -m venv .venv

# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

# 2. install dependencies
pip install -r requirements.txt

# 3. generate the synthetic dataset (needs no dependencies — pure stdlib)
python scripts/generate.py --payments 1000 --seed 42

# 4. reconcile it and print the summary (the deterministic engine, zero LLM calls)
python scripts/reconcile.py

# 5. score every decision against ground truth and regenerate EVALUATION.md
python scripts/evaluate.py            # add --quick to skip the heavy benchmarks

# 6. investigate the flagged tail. Works with no API key at all:
python scripts/investigate.py --limit 5 --offline
# with a key in .env (see .env.example), drop --offline to let the model reason:
python scripts/investigate.py --limit 5
# on the Gemini free tier (5 requests/minute), keep a live run small so it
# doesn't trip the rate limit — the model needs one step to gather and one
# to conclude, so use two steps over two records (<=4 requests):
python scripts/investigate.py --limit 2 --max-steps 2
# not sure which model your key can call? list them:
python scripts/investigate.py --list-models

# 7. run the tests
python -m pytest        # or run each tests/test_*.py file directly

# 8. launch the API + dashboard (Day 5)
python scripts/serve.py               # serves the API at http://127.0.0.1:8000
# in a second terminal, for the dashboard UI:
cd frontend && npm install && npm run dev   # http://127.0.0.1:5173
```

## The dataset & ground truth

`generate.py` builds a realistic, fully-labelled batch and **deliberately injects anomalies** so the engine has something real to catch. Every record carries a ground-truth label and the resolution a correct system *should* reach:

| Anomaly | What it models | Expected behaviour |
|---|---|---|
| `clean` | everything agrees | auto-match |
| `utr_garbled` | UTR obscured/typo'd in the bank narration | auto-match (fuzzy) |
| `date_shift` | bank credit posted a few days late | auto-match (date window) |
| `amount_mismatch` | bank credit ≠ settlement net | **exception** |
| `missing_bank_credit` | settlement never hit the bank | **exception** |
| `missing_settlement` | payment captured but never settled | **exception** |
| `duplicate_payment` | same charge captured twice | **exception** |
| `fee_discrepancy` | fee ≠ expected rate | **exception** |
| `tax_discrepancy` | tax ≠ 18% of fee | **exception** |
| `refund_not_reflected` | refund exists but not deducted | **exception** |
| `ambiguous_match` | two candidates, identical amount+date, no UTR | **escalate** |
| `unknown_bank_credit` | money in with no settlement behind it | **exception** |

The same seed always produces the same data, so benchmark numbers are reproducible on any machine.

## Results

Full numbers, and the methodology behind them, live in
**[`EVALUATION.md`](EVALUATION.md)** — which is *generated* by
`python scripts/evaluate.py`, not hand-written, so it cannot drift from reality.

The dataset is intentionally dominated by healthy records, because real payment
traffic is. That makes **raw accuracy a weak metric**: a system that blindly
approved everything would still score ~90%. So the headline number is not
accuracy — it's how often the engine **auto-approved something that actually
needed a human**. In finance that is the only truly expensive mistake, and the
target is zero.

Measured on the full **1,127-record** batch (1,010 payments · 58 settlements ·
59 bank credits), with **zero LLM calls**:

| Metric | Result |
|---|---|
| **Critical errors** (auto-approved something that needed a human) | **0** |
| Auto-match precision | **100.00%** |
| False alarms (clean records needlessly flagged) | 0 |
| Resolution accuracy (auto-match / exception / escalate) | 100.00% |
| Anomaly-type accuracy across all 12 classes | 100.00% (macro-F1 `1.0`) |
| Throughput | ~34,000 records/sec, single core |

Of those 1,127 records, **81 genuinely required human attention** and 1,046 were
clean; the engine sorted them without signing off on a single broken record.

**The aggregate is not carried by the easy cases.** Settlement-to-bank matching
is the hard part and payments only need arithmetic, so they're scored separately:
settlements 100.00%, bank credits 100.00%, payments 100.00%.

**It holds up when pushed.** 100% and zero critical errors across 8 random
seeds; on a deliberately hostile dataset where most settlements carry a defect
(3,451 records, 470 needing human review) it still scored 100% with zero
critical errors; and it sustains 100% accuracy up to **11,007 records** — 11× the
track's 1,000-record bar.

### Why a perfect score should make you suspicious

It should — so the project attacks its own numbers rather than presenting them:

- **The engine never sees the labels.** Matching and verification code contains
  no reference to ground truth, and a test asserts byte-identical output with
  labels present vs. absent.
- **The scorer is proven capable of failing.** `tests/test_evaluation.py`
  deliberately corrupts the engine's output and asserts the metrics catch it. A
  harness that can only ever report 100% is not evidence of anything.
- **The tolerances are justified empirically, not asserted.** Widening the
  amount tolerance from `Rs 1.00` to `Rs 10,000` takes critical errors from **0
  to 39** — that sweep is what justifies the default.
- **The honest limitation:** these are *labelled synthetic* records. Real bank
  narrations are messier, and an absolute amount tolerance cannot be right for
  both a ₹100 payment and a ₹2,00,000 payout. `EVALUATION.md` lists five such
  limitations in full.

## The AI investigation layer

The deterministic engine withholds roughly 5–10% of records. That queue is the
only thing the LLM ever sees, and it is given no authority over the outcome.

Each investigation runs in three stages. First a **deterministic evidence plan**
keyed on the anomaly type gathers facts before the model is consulted at all —
so the evidence is identical whether or not an API key is present. Then a
**bounded tool loop** (default 3 steps) lets the model request more from a
registry of 14 read-only tools; anything outside that registry is refused, and
one of the tools is `compare_amounts`, which exists so the model has no excuse
to do arithmetic in its head. Finally the model's prose passes through
**claim verification**: every money figure, record identifier and conclusion is
extracted and checked against the facts the tools actually returned.

If any claim is unsupported or contradicted, the model's text is **discarded**
and a deterministic finding is shown instead, with `withheld_reason` recorded.
The user never sees an unverified number.

Every step — each tool call, each model reply, each verification verdict —
appends to a hash-chained audit log where each entry carries the SHA-256 of the
one before it. Editing a payload, deleting an event, or reordering the log all
break the chain, and `verify()` says which. Committed tests prove this: one
seeds a model that fluently fabricates a rupee figure and a nonexistent
settlement id, and asserts both are flagged, the finding is withheld, and the
serialised output never claims to be verified.

Because the fallback is a real answer rather than an error, **the system
degrades instead of failing** — `python scripts/investigate.py --offline`
produces correct findings with zero API calls.

## The dashboard (Day 5)

A FastAPI service (`backend/api/`) exposes the engine and agent over HTTP, and a
React + Vite + Tailwind + Recharts dashboard (`frontend/`) reads it. The API owns
no logic of its own — it calls the same `reconcile` and `Investigator` the CLI
uses and serialises their existing output, so nothing here can drift from the
tested code. Reconciliation runs once at startup and is cached; investigations
default to the deterministic offline path (instant, no key needed), and any single
record can be investigated **live** on demand from the UI.

| Method | Route | Returns |
|---|---|---|
| GET | `/api/summary` | headline metrics and distributions |
| GET | `/api/exceptions` | the full exception queue |
| GET | `/api/investigations` | cached offline investigations |
| GET | `/api/investigation/{id}` | one investigation |
| GET | `/api/audit` | the hash-chained audit log + `chain_valid` |
| POST | `/api/investigate/{id}?live=true` | a fresh live run for one record |
| POST | `/api/chat/{id}` | a grounded, verified answer to a question about one record |

```bash
python scripts/serve.py                      # API at http://127.0.0.1:8000 (docs at /docs)
cd frontend && npm install && npm run dev    # dashboard at http://127.0.0.1:5173
```

In development Vite proxies `/api` to the Python server. For a single-process
demo, `npm run build` emits `frontend/dist`, which the API then serves at `/`.
The dashboard shows the headline metrics, anomaly/resolution charts, the
clickable exception queue, a per-record investigation drawer with the
verification badge and tool-call evidence (plus a **Run live** button), and the
audit trail with its chain-intact banner.

### Investigation chat (Day 6)

The investigation drawer includes a **grounded chat**: a controller can ask about
a flagged record in plain language (*"why was this flagged?"*, *"what should a
human check?"*) and get an answer held to the same contract as the investigator.
Chat reuses the record's already-computed tool evidence, and every reply passes
through the same `verify_finding` gate — so a chat answer can never state a figure
or record id that isn't traceable to the computed data. Each answer is badged with
its source (deterministic vs. model) and verification verdict; if a live model's
text fails verification it is **withheld** and the deterministic answer is shown
instead, with the reason. Offline (the default) the chat routes the question to the
deterministic finding, so it works with no API key. Exposed at
`POST /api/chat/{id}` with body `{question, history, live}`; `backend/agent/chat.py`
holds the logic and is unit-tested independently of the API in
`tests/test_chat.py` (including an adversarial model whose fabricated chat reply
must be caught and withheld).

## Roadmap

- [x] **Day 1** — Repo scaffold + seeded synthetic data generator with ground-truth labels & injected anomalies
- [x] **Day 2** — Deterministic reconciliation engine + arithmetic verification + confidence tiers
- [x] **Day 3** — Evaluation harness + metrics ([`EVALUATION.md`](EVALUATION.md))
- [x] **Day 4** — AI investigation agent + verification layer + hash-chained audit trail
- [x] **Day 5** — FastAPI API + React dashboard
- [x] **Day 6** — Investigation chat UI + verification tests
- [ ] **Day 7** — Demo video + final metrics

**Future work (beyond the buildathon):** forward cash forecasting, exception-learning from human resolutions, and a cross-system "financial truth graph".

## License

MIT
