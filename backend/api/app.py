"""FastAPI application for the Finance Guardian dashboard.

Design notes:

* **The API owns no logic.** It calls the same ``reconcile`` and ``Investigator``
  the CLI uses, then serialises their existing ``as_dict()`` output. There is no
  second implementation of anything that could drift from the tested one.
* **Reconciliation is cached at startup.** It is deterministic and fast, so one
  run at boot serves every request identically.
* **Investigations default to offline.** The dashboard is instant and needs no API
  key; the deterministic finding is always shown. A single record can be
  investigated *live* on demand (``POST /api/investigate/{id}?live=true``) so the
  verified-model-finding path is demonstrable in the UI without running the whole
  queue against a rate-limited free tier.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import List

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from backend.agent import (
    AuditLog, Investigator, OfflineProvider,
    dataset_identifiers, describe_provider, get_provider,
)
from backend.agent.chat import answer_chat
from backend.reconciliation import reconcile
from backend.reconciliation.loader import load_dataset


class ChatTurn(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    question: str
    history: List[ChatTurn] = []
    live: bool = False


@dataclass
class GuardianService:
    """Loads data once, reconciles once, caches offline investigations."""

    data_dir: str | None = None
    _dataset: object = field(default=None, init=False)
    _report: object = field(default=None, init=False)
    _offline_cache: dict = field(default_factory=dict, init=False)
    _offline_audit: AuditLog = field(default=None, init=False)
    _known_ids: object = field(default=None, init=False)

    def __post_init__(self) -> None:
        self._dataset = load_dataset(self.data_dir)
        self._report = reconcile(self._dataset)
        self._known_ids = dataset_identifiers(self._dataset)
        # One offline pass over the whole exception queue, cached for the UI.
        self._offline_audit = AuditLog()
        inv = Investigator(self._dataset, self._report,
                           provider=OfflineProvider("dashboard default"),
                           audit=self._offline_audit)
        self._offline_cache = {i.record_id: i.as_dict()
                               for i in inv.investigate_queue(max_steps=1)}

    # ----------------------------------------------------------------- reads #
    def summary(self) -> dict:
        s = self._report.summary()
        queue = [r for r in self._report.results if r.resolution != "auto_match"]
        s["exception_queue"] = len(queue)
        s["auto_resolved"] = s["records_processed"] - len(queue)
        return s

    def exceptions(self) -> list[dict]:
        return [r.as_dict() for r in self._report.results if r.resolution != "auto_match"]

    def investigations(self) -> list[dict]:
        return list(self._offline_cache.values())

    def investigation(self, record_id: str) -> dict:
        if record_id not in self._offline_cache:
            raise KeyError(record_id)
        return self._offline_cache[record_id]

    def audit(self) -> dict:
        return {"summary": self._offline_audit.summary(),
                "events": [e.as_dict() for e in self._offline_audit.events]}

    # --------------------------------------------------------- on-demand run #
    def investigate_now(self, record_id: str, live: bool, max_steps: int) -> dict:
        """Run a fresh investigation for one record, offline or live.

        Uses a scoped audit log so the returned trail covers just this run.
        """
        if record_id not in self._offline_cache:
            raise KeyError(record_id)
        provider = get_provider() if live else OfflineProvider("offline requested")
        audit = AuditLog()
        started = time.perf_counter()
        inv = Investigator(self._dataset, self._report, provider=provider, audit=audit)
        result = inv.investigate(record_id, max_steps=max_steps).as_dict()
        return {
            "provider": describe_provider(provider),
            "elapsed_seconds": round(time.perf_counter() - started, 2),
            "investigation": result,
            "audit": {"summary": audit.summary(),
                      "events": [e.as_dict() for e in audit.events]},
        }

    def chat(self, record_id: str, question: str, history: list, live: bool) -> dict:
        """Answer a natural-language question about one flagged record.

        Reuses the cached offline investigation as evidence, so every figure the
        answer states is checked against tool output that was actually computed.
        """
        if record_id not in self._offline_cache:
            raise KeyError(record_id)
        cached = self._offline_cache[record_id]
        tool_results = [tc.get("result") for tc in cached.get("tool_calls", [])]
        provider = get_provider() if live else OfflineProvider("chat offline")
        audit = AuditLog()
        result = answer_chat(
            record_ctx={k: cached.get(k) for k in
                        ("record_id", "record_type", "anomaly", "resolution", "confidence")},
            tool_results=tool_results,
            deterministic_answer=cached.get("presented_finding", ""),
            known_ids=self._known_ids,
            resolution=cached.get("resolution"),
            provider=provider,
            question=question,
            history=history,
            audit=audit,
        )
        result["audit"] = {"summary": audit.summary(),
                           "events": [e.as_dict() for e in audit.events]}
        return result


def create_service(data_dir: str | None = None) -> GuardianService:
    return GuardianService(data_dir)


# --------------------------------------------------------------------------- #
# App factory
# --------------------------------------------------------------------------- #
def build_app(data_dir: str | None = None) -> FastAPI:
    app = FastAPI(title="Finance Guardian API", version="1.0",
                  description="Read layer over the reconciliation engine and AI agent.")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"], allow_headers=["*"],
    )

    service: dict = {}

    @app.on_event("startup")
    def _boot() -> None:
        service["s"] = create_service(data_dir)

    def _svc() -> GuardianService:
        return service["s"]

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "ready": "s" in service}

    @app.get("/api/summary")
    def summary() -> dict:
        return _svc().summary()

    @app.get("/api/exceptions")
    def exceptions() -> List[dict]:
        return _svc().exceptions()

    @app.get("/api/investigations")
    def investigations() -> List[dict]:
        return _svc().investigations()

    @app.get("/api/investigation/{record_id}")
    def investigation(record_id: str) -> dict:
        try:
            return _svc().investigation(record_id)
        except KeyError:
            raise HTTPException(404, f"no investigation for '{record_id}'")

    @app.get("/api/audit")
    def audit() -> dict:
        return _svc().audit()

    @app.post("/api/investigate/{record_id}")
    def investigate_now(record_id: str, live: bool = False, max_steps: int = 2) -> dict:
        try:
            return _svc().investigate_now(record_id, live=live,
                                          max_steps=max(1, min(max_steps, 4)))
        except KeyError:
            raise HTTPException(404, f"unknown record '{record_id}'")

    @app.post("/api/chat/{record_id}")
    def chat(record_id: str, body: ChatRequest) -> dict:
        try:
            return _svc().chat(record_id, question=body.question,
                               history=[t.model_dump() for t in body.history],
                               live=body.live)
        except KeyError:
            raise HTTPException(404, f"unknown record '{record_id}'")

    _mount_frontend(app)
    return app


def _mount_frontend(app: FastAPI) -> None:
    """Serve the built dashboard at / if ``frontend/dist`` exists.

    Kept optional so the API runs (and is testable) with no frontend build. API
    routes are registered before this mount, so they always take precedence.
    """
    from pathlib import Path

    from backend.config import PROJECT_ROOT

    dist = Path(PROJECT_ROOT) / "frontend" / "dist"
    if dist.is_dir():
        from fastapi.staticfiles import StaticFiles
        app.mount("/", StaticFiles(directory=str(dist), html=True), name="frontend")


app = build_app()
