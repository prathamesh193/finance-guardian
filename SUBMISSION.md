# Finance Guardian — Razorpay AI Buildathon 2026 Submission

**Track 04 — AI Finance Controller** ("run the books and the cash position")

Repo: https://github.com/prathamesh193/finance-guardian · License: MIT

This file holds the three answers the submission form asks for, a 5-minute video
script, a metrics snapshot, and clone/run instructions for the judges. Everything
here is reproducible from the repo — no cherry-picked numbers.

---

## 1. Project Objectives — what it solves

Every merchant's money moves through many systems — payments, refunds, fees,
taxes, settlements, and finally the bank. Before a finance team can trust the
books, someone has to answer one tedious question by hand: **did everything
actually reconcile?** As AI starts *doing* finance work, the bottleneck is no
longer doing the work — it's **proving the work is correct**.

Finance Guardian is that control layer. It closes one finance-ops loop end to end
— **payments → settlements → bank credits** — and behaves like a finance
controller rather than a spreadsheet macro:

- It **reconciles** each settlement to its bank credit and verifies the money math
  (`net = gross − fee − tax − refund + adjustment`).
- It **scores every decision** with a confidence level and routes it:
  auto-resolve, AI-investigate, or escalate to a human.
- It **refuses to auto-approve anything it cannot prove**, handing those cases to
  a person with the evidence attached — because in finance, a wrong auto-match is
  far more expensive than an escalation.
- An **AI agent investigates the ambiguous tail** (~5–10% of records) but is given
  no authority over the outcome: every figure it states is verified against
  computed facts before a human sees it, and unverifiable claims are discarded.
- Every action lands in a **tamper-evident audit trail**, and the whole system
  **measures itself** against known ground truth.

The core insight: **AI is the investigator, not the source of truth.** All
arithmetic, matching and verification is deterministic Python; the LLM only
chooses which read-only tools to call and explains findings. The system works
with **zero LLM calls**, so a demo never hard-fails if an API is down.

---

## 2. Video pitch (5 min)

**Link:** _<paste your unlisted YouTube/Loom link here after recording>_

<!-- SCRIPT_MARKER -->

**Recording setup:** have the API running (`python scripts/serve.py`) and the
dashboard open (`npm run dev` → localhost:5173). Screen-record at 1080p. Read the
beats below in a calm, confident tone — the story is *"deterministic core you can
trust + an AI investigator that can't lie to you."*

**[0:00–0:30] The problem.**
"Every merchant's money flows through payments, fees, taxes, settlements and
finally the bank. Before a finance team closes the books, they have to prove it
all reconciles — by hand. As AI starts doing finance work, the hard part isn't
generating the work anymore, it's *verifying* it. That's what Finance Guardian
does."

**[0:30–1:15] What it is (show the dashboard header + metric cards).**
"It closes one loop end to end — payments to settlements to bank credits — on a
batch of over 1,100 synthetic records. Here's the honest scorecard: 1,127 records
reconciled, 93% auto-resolved, 81 sent to human review, tens of thousands of
records per second, and the audit chain is intact. The key design rule:
deterministic Python owns all the arithmetic and matching. The AI never decides a
match — it only investigates the tail."

**[1:15–2:15] Reconciliation + honesty (show the two charts + exception queue).**
"Every anomaly type is caught — garbled bank references, amount mismatches,
missing settlements, duplicate charges, fee and tax discrepancies. The resolution
mix shows 93% auto-matched, and the rest split into exceptions and escalations.
Crucially, the number I judge this on isn't accuracy — it's *critical errors*:
times it auto-approved something that actually needed a human. That number is
**zero**, across 1,127 records, across 8 random seeds, and even on a hostile
dataset where most settlements are broken."

**[2:15–3:30] The AI investigator (open one exception record).**
"Click any flagged record and the investigation drawer opens. First the
deterministic finding — computed, always correct, no AI involved. Below it, the
evidence: the exact read-only tools that were run. Now I'll hit **Run live** —
this sends the case to the model. It reasons over the same verified tools, and
its answer passes through claim verification: every rupee figure and record ID it
states is checked against the computed facts. If it checks out, it's badged
**Verified**. If the model fabricates a number or a record that doesn't exist, its
text is **withheld** and the deterministic answer is shown instead — you'll never
see an unverified number. We prove this with a test that feeds in a lying model
and asserts it gets caught."

**[3:30–4:15] Chat + audit trail.**
"I can also just ask about the record in plain language — 'why was this flagged?'
— and the answer is held to the exact same contract: grounded in the evidence, or
withheld. And every single step — every tool call, every model reply, every
verdict — is written to a hash-chained audit log. Change one entry and the chain
breaks and tells you where. This is what makes an AI finance action *defensible*."

**[4:15–5:00] Why trust a perfect score + close.**
"A perfect score should make you suspicious — so the project attacks its own
numbers. The engine never sees the ground-truth labels. The scorer is proven able
to fail — a test corrupts the output and checks the metrics catch it. And the
tolerances are justified empirically, not asserted. It's all reproducible from the
repo with three commands. Finance Guardian: a deterministic core you can trust,
and an AI investigator that can't lie to you. Thanks for watching."

---

## 3. Build challenges and technical obstacles

**a) Making a perfect score believable.** A reconciliation engine that reports
100% is a red flag, not a result. The obstacle was *proving* the score is real
rather than a self-fulfilling artifact. Solved three ways: (1) the engine is
**ground-truth-blind** — matching/verification code contains no reference to the
labels, and a test asserts byte-identical output whether labels are present or
absent; (2) the scorer is **proven able to fail** — a test deliberately corrupts
the engine's output and asserts the metrics catch it; (3) tolerances are justified
by a **sensitivity sweep** — widening the amount tolerance from Rs 1 to Rs 10,000
takes critical errors from 0 to 39, which is what justifies the strict default.

**b) Stopping the AI from lying convincingly.** An LLM will fluently state a wrong
rupee figure or cite a settlement that doesn't exist. Letting that reach a
controller is the worst failure mode in finance. Solved with a **verification
layer**: every money figure, record ID and conclusion is extracted from the
model's prose and checked against the facts the tools actually returned; anything
unsupported or contradicted causes the model's text to be **discarded** and a
deterministic answer shown instead. A committed test seeds a model that fabricates
`Rs 987654.32` and a fake settlement ID and asserts both are caught and withheld.

**c) A false positive that withheld *every* valid finding.** On the first live
Gemini run, zero model findings were presented. The verifier was flagging the
model's *own vocabulary* — words like `call_tool` and tool names like
`get_settlement` — as fabricated record IDs, because they're ID-shaped. Fixed by
only treating a token as a record-ID *claim* if its prefix matches a real dataset
prefix (`pay_`, `setl_`, `bank_`, …); the adversarial guardrail stays strict
(a fake ID using a real prefix is still caught). Four regression tests lock this.

**d) Gemini auth and model drift.** Live calls failed with a 401 ("Expected OAuth
2 access token"). The new `AQ.`-format API keys must be sent via the
`x-goog-api-key` header, not as a Bearer token; the default model name had also
been retired, returning 404. Fixed the header, defaulted to a current model, and
added a `--list-models` command. Added bounded retry with `Retry-After` handling
for the free tier's 5-requests/minute rate limit.

**e) Python 3.8 compatibility.** The target machine runs Python 3.8. Modern
syntax kept crashing — `str.removeprefix` (3.9+), and most subtly, FastAPI
**evaluates route return annotations at startup**, so a builtin-subscript generic
like `-> list[dict]` raises `TypeError` under `from __future__ import annotations`
on 3.8. Fixed by using `typing.List[dict]` on routes and auditing the codebase for
other 3.9+ features. Also trimmed `requirements.txt` of two heavyweight
dependencies (`pandas`, `google-generativeai`) that were declared but never
imported — one of them was the thing blocking install on 3.8.

**f) Keeping the API from becoming a second source of truth.** It would have been
easy to re-implement logic in the web layer and let it drift from the tested core.
The API owns **no logic** — it calls the same `reconcile` and `Investigator` the
CLI uses and serialises their existing output, so nothing on screen can disagree
with the tested code.

---

## Final metrics snapshot

Measured on the full **1,127-record** batch, **zero LLM calls**. Full report and
methodology in [`EVALUATION.md`](EVALUATION.md) (auto-generated, not hand-typed).

| Metric | Result |
|---|---|
| **Critical errors** (auto-approved something that needed a human) | **0** |
| Auto-match precision | 100.00% |
| Resolution accuracy (auto-match / exception / escalate) | 100.00% |
| Anomaly-type accuracy (12 classes, macro-F1) | 100.00% (1.0) |
| False alarms | 0 |
| Throughput | ~34,000 records/sec, single core (higher on faster machines) |
| Holds at scale | 100% / 0 critical up to **11,007 records** (11× the track's bar) |
| Robustness | 100% / 0 critical across 8 random seeds and a hostile stress dataset |
| Automated tests | **91**, all passing (engine, evaluation, agent, chat, generator) |

---

## How a judge can clone and run it

**Prerequisites:** Python 3.8+ (the core, generator and agent are pure stdlib —
no third-party packages needed to see the headline result) and Node.js LTS for
the dashboard.

```bash
# 1. clone
git clone https://github.com/prathamesh193/finance-guardian.git
cd finance-guardian

# 2. (optional) virtual environment + install the web/dev deps
python -m venv .venv
.venv\Scripts\activate        # Windows   (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt

# 3. generate the synthetic dataset (pure stdlib, deterministic)
python scripts/generate.py --payments 1000 --seed 42

# 4. reconcile and print the summary — the deterministic core, zero LLM calls
python scripts/reconcile.py

# 5. score every decision against ground truth and regenerate EVALUATION.md
python scripts/evaluate.py

# 6. investigate the flagged tail — works with NO API key at all
python scripts/investigate.py --limit 5 --offline

# 7. run the full test suite (91 tests)
python -m pytest

# 8. launch the API + dashboard
python scripts/serve.py                        # API at http://127.0.0.1:8000
cd frontend && npm install && npm run dev      # dashboard at http://127.0.0.1:5173
```

A live AI run is optional and needs a free Gemini key in a local `.env` (see
`.env.example`); the entire system is fully demonstrable without one.

---

## Roadmap

- [x] **Day 1** — Seeded synthetic data generator with ground-truth labels + injected anomalies
- [x] **Day 2** — Deterministic reconciliation engine + arithmetic verification + confidence tiers
- [x] **Day 3** — Evaluation harness + auto-generated metrics report
- [x] **Day 4** — AI investigation agent + claim-verification layer + hash-chained audit trail
- [x] **Day 5** — FastAPI API + React dashboard
- [x] **Day 6** — Grounded investigation chat + verification tests
- [ ] **Day 7** — Demo video + final polish

**Beyond the buildathon:** forward cash forecasting, exception-learning from human
resolutions (the engine gets smarter as reviewers resolve cases), a hybrid
absolute-plus-percentage amount tolerance, and a cross-system "financial truth
graph" spanning orders, payments, settlements and the bank.

