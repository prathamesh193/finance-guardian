"""Tamper-evident audit trail.

A finance system's log is not just a debugging aid — it is the artifact an
auditor reads to decide whether to trust a decision. A plain log file is weak
evidence: anyone can edit a line after the fact and nothing reveals it.

So every entry here carries the SHA-256 hash of the entry before it, forming a
chain. Altering, deleting, or reordering any entry breaks every hash downstream,
and :meth:`AuditLog.verify` reports exactly where the break is. That turns
"trust me, this is what happened" into something checkable.

The log records *both* deterministic engine decisions and every LLM interaction
(prompt, raw response, which tools were called, and whether each claim survived
verification), so an investigation can be replayed end to end.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

GENESIS = "0" * 64


def _canonical(obj: Any) -> str:
    """Stable JSON so the same content always hashes identically.

    Sorted keys and no incidental whitespace; ``Decimal`` becomes a string so we
    never hash a float's rounding artefacts.
    """
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=_coerce)


def _coerce(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "value"):        # Enum
        return value.value
    return str(value)


@dataclass
class AuditEvent:
    seq: int
    timestamp: str
    actor: str          # "engine" | "agent" | "verifier" | "human"
    action: str         # short verb, e.g. "tool_call", "llm_response"
    target: str         # record id the action concerns
    payload: dict = field(default_factory=dict)
    prev_hash: str = GENESIS
    hash: str = ""

    def compute_hash(self) -> str:
        body = {
            "seq": self.seq,
            "timestamp": self.timestamp,
            "actor": self.actor,
            "action": self.action,
            "target": self.target,
            "payload": self.payload,
            "prev_hash": self.prev_hash,
        }
        return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()

    def as_dict(self) -> dict:
        return json.loads(_canonical(asdict(self)))


class AuditLog:
    """Append-only, hash-chained event log."""

    def __init__(self, clock: Callable[[], datetime] | None = None):
        self.events: list[AuditEvent] = []
        # injectable clock keeps tests deterministic
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # ---------------------------------------------------------------- append #
    def append(self, actor: str, action: str, target: str = "", **payload) -> AuditEvent:
        prev = self.events[-1].hash if self.events else GENESIS
        event = AuditEvent(
            seq=len(self.events),
            timestamp=self._clock().isoformat(),
            actor=actor,
            action=action,
            target=target,
            payload=json.loads(_canonical(payload)),
            prev_hash=prev,
        )
        event.hash = event.compute_hash()
        self.events.append(event)
        return event

    # ---------------------------------------------------------------- verify #
    def verify(self) -> tuple[bool, str | None]:
        """Re-walk the chain. Returns ``(ok, reason)``.

        Detects three distinct kinds of tampering: edited content (hash no
        longer matches the body), a broken link (``prev_hash`` doesn't match the
        previous entry), and reordering/deletion (sequence numbers not
        contiguous).
        """
        expected_prev = GENESIS
        for i, e in enumerate(self.events):
            if e.seq != i:
                return False, f"sequence gap at index {i}: seq={e.seq}"
            if e.prev_hash != expected_prev:
                return False, f"broken link at seq {e.seq}: prev_hash mismatch"
            if e.hash != e.compute_hash():
                return False, f"content altered at seq {e.seq}: hash mismatch"
            expected_prev = e.hash
        return True, None

    # ------------------------------------------------------------------ i/o #
    def to_jsonl(self) -> str:
        return "\n".join(_canonical(e.as_dict()) for e in self.events)

    def write(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.to_jsonl() + "\n", encoding="utf-8")
        return p

    @classmethod
    def load(cls, path: str | Path) -> AuditLog:
        log = cls()
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.strip():
                log.events.append(AuditEvent(**json.loads(line)))
        return log

    # --------------------------------------------------------------- helpers #
    def for_target(self, target: str) -> list[AuditEvent]:
        return [e for e in self.events if e.target == target]

    def summary(self) -> dict:
        actions: dict[str, int] = {}
        for e in self.events:
            actions[e.action] = actions.get(e.action, 0) + 1
        ok, reason = self.verify()
        return {
            "events": len(self.events),
            "actions": actions,
            "chain_valid": ok,
            "chain_error": reason,
            "head_hash": self.events[-1].hash if self.events else GENESIS,
        }

    def __len__(self) -> int:
        return len(self.events)


__all__ = ["AuditLog", "AuditEvent", "GENESIS"]
