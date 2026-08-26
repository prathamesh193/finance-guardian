"""Normalization helpers for matching noisy bank data.

Bank statements are messy: a UTR (Unique Transaction Reference) might be split
into 4-digit chunks, buried inside free-text narration, or missing entirely.
These helpers turn that mess into comparable values.

Fuzzy matching prefers ``rapidfuzz`` (fast, C-backed) but falls back to the
standard library's ``difflib`` if it isn't installed. That fallback is a
deliberate design choice: the deterministic core must run even in a bare
environment, so nothing here is allowed to hard-fail on a missing dependency.
"""

from __future__ import annotations

import re

try:  # pragma: no cover - exercised implicitly by whichever branch is installed
    from rapidfuzz import fuzz as _fuzz

    _HAVE_RAPIDFUZZ = True
except ImportError:  # pragma: no cover
    import difflib

    _HAVE_RAPIDFUZZ = False


_DIGITS_RE = re.compile(r"\d+")


def digits_only(text: str | None) -> str:
    """Strip everything but digits. ``'4201 9428 6974'`` -> ``'420194286974'``."""
    if not text:
        return ""
    return re.sub(r"\D", "", text)


def clean_utr(utr: str | None) -> str:
    """Canonical UTR form: digits only, no spaces/dashes. Empty string if absent."""
    return digits_only(utr)


def ratio(a: str, b: str) -> float:
    """Similarity of two strings on a 0-100 scale (0 if either is empty)."""
    if not a or not b:
        return 0.0
    if _HAVE_RAPIDFUZZ:
        return float(_fuzz.ratio(a, b))
    return difflib.SequenceMatcher(None, a, b).ratio() * 100.0


def best_utr_match_in_narration(narration: str | None, utr: str) -> float:
    """How strongly a settlement's UTR appears inside a bank narration (0-100).

    Handles the ``utr_garbled`` case, where the reference is chunked with spaces
    and has a digit or two flipped. We compare the target UTR against (a) all
    digits in the narration concatenated, and (b) each individual digit run,
    and keep the best score. Returns 0 when the narration carries no digits
    (e.g. the ambiguous ``"NEFT CR RAZORPAY SETTLEMENT"`` line), which correctly
    denies false corroboration.
    """
    utr = clean_utr(utr)
    if not utr or not narration:
        return 0.0
    candidates = _DIGITS_RE.findall(narration)
    if not candidates:
        return 0.0
    joined = "".join(candidates)
    best = ratio(utr, joined)
    for run in candidates:
        best = max(best, ratio(utr, run))
    return best


def fuzzy_backend() -> str:
    """Report which similarity backend is active (for the run banner/audit)."""
    return "rapidfuzz" if _HAVE_RAPIDFUZZ else "difflib (stdlib fallback)"
