"""CLI: serve the Finance Guardian API (and the dashboard, if built).

    python scripts/serve.py                 # http://127.0.0.1:8000
    python scripts/serve.py --port 9000
    python scripts/serve.py --reload        # auto-reload during development

The API is at /api/*; if ``frontend/dist`` exists it is served at /. During
frontend development run Vite separately (``npm run dev`` in frontend/) — it
proxies /api to this server.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    ap = argparse.ArgumentParser(description="Serve the Finance Guardian API.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--reload", action="store_true", help="auto-reload on code changes")
    args = ap.parse_args()

    try:
        import uvicorn
    except ImportError:
        print("uvicorn is not installed. Run:  pip install -r requirements.txt")
        return 1

    print(f"Finance Guardian API -> http://{args.host}:{args.port}  (docs at /docs)")
    uvicorn.run("backend.api.app:app", host=args.host, port=args.port, reload=args.reload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
