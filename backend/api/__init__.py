"""HTTP API for the Finance Guardian dashboard (Day 5).

The API is a thin read layer over the existing engine and agent — it computes
nothing itself. Reconciliation runs once at startup and is cached; investigations
default to the deterministic offline path (fast and free), and a single record can
be investigated live on demand from the UI.
"""

from .app import build_app, create_service

__all__ = ["build_app", "create_service"]
