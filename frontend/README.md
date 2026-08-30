# Finance Guardian — Dashboard

React + Vite + Tailwind + Recharts UI for the Finance Guardian reconciliation
engine and AI agent. It reads everything from the FastAPI server under `/api`
and computes nothing itself.

## Run it

The dashboard talks to the API, so start the API first (from the repo root):

```bash
pip install -r requirements.txt
python scripts/serve.py            # http://127.0.0.1:8000
```

Then, in this `frontend/` directory:

```bash
npm install
npm run dev                        # http://127.0.0.1:5173
```

In development, Vite proxies `/api` to `http://127.0.0.1:8000`, so the single
`npm run dev` command gives you the full app with live data.

## Production build

```bash
npm run build                      # emits frontend/dist
```

The FastAPI server automatically serves `frontend/dist` at `/` when it exists,
so after building you can open the dashboard at `http://127.0.0.1:8000` with no
separate dev server.

## What it shows

- **Overview** — headline metrics (records reconciled, auto-resolved %, exception
  queue, throughput, audit-chain status), anomaly and resolution charts, and the
  full exception queue. Click any row to open its investigation.
- **Investigation drawer** — the deterministic finding with a verification badge,
  the tool-call evidence trail, and a **Run live** button that runs the model
  against the same verified tools (findings are checked claim-by-claim before
  being shown).
- **Audit trail** — the tamper-evident SHA-256 hash chain over every agent action.
