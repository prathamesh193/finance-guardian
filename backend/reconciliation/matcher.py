"""Match settlements to bank credits.

Strategy, highest-confidence signal first:

1. **Exact UTR** — a bank reference number is authoritative. If a settlement's
   UTR appears on exactly one bank credit, that is the counterpart, full stop
   (the amount is checked *afterwards* by the verifier, so an amount mismatch is
   still matched here — we found the money, it just doesn't add up).

2. **Amount + date** — for credits whose UTR is missing from the statement
   (garbled into the narration, or genuinely absent). We build a bipartite graph
   linking each remaining settlement to every remaining bank credit with the
   same amount (within tolerance) and a plausible date, then look at connected
   components:

       (1 settlement, 1 bank)  -> a match
       (1 settlement, 0 banks) -> the settlement never hit the bank  (missing)
       (0 settlements, 1 bank) -> money with no settlement behind it  (unknown)
       (anything larger)       -> two+ candidates share amount+date, no UTR to
                                   break the tie -> genuinely ambiguous -> escalate

The component view is what makes the ambiguous case fall out naturally instead
of being hand-coded: identical twins that can't be told apart end up in the same
component and are all escalated, rather than one being guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from backend.config import AMOUNT_TOLERANCE, DATE_TOLERANCE_DAYS
from backend.models import BankTransaction, Settlement

from . import normalize


@dataclass
class SettlementMatch:
    """How (and whether) a single settlement matched a bank credit."""

    settlement_id: str
    bank_id: str | None = None
    method: str = "none"            # "utr" | "amount_date" | "none"
    ambiguous: bool = False
    candidate_ids: list[str] = field(default_factory=list)
    date_delta_days: int | None = None
    amount_delta: Decimal | None = None
    narration_ratio: float = 0.0


@dataclass
class MatchOutcome:
    """Result of matching an entire batch."""

    settlement_matches: dict[str, SettlementMatch]   # settlement_id -> match
    ambiguous_bank_ids: set[str]                     # banks stuck in an ambiguous cluster
    unknown_bank_ids: set[str]                       # banks with no settlement behind them
    # bank_id -> settlement_id, for banks that matched 1:1 (either pass)
    bank_to_settlement: dict[str, str]


def _within_amount(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= AMOUNT_TOLERANCE


def _date_delta(bank: BankTransaction, settlement: Settlement) -> int:
    return (bank.txn_date - settlement.settlement_date).days


def match_settlements(
    settlements: list[Settlement],
    bank_txns: list[BankTransaction],
) -> MatchOutcome:
    matches: dict[str, SettlementMatch] = {
        s.settlement_id: SettlementMatch(settlement_id=s.settlement_id) for s in settlements
    }
    bank_to_settlement: dict[str, str] = {}
    consumed_banks: set[str] = set()

    # ---- Pass 1: exact UTR --------------------------------------------------- #
    # UTRs are unique per settlement/credit, so this is an unambiguous 1:1 map.
    bank_by_utr: dict[str, BankTransaction] = {}
    for b in bank_txns:
        u = normalize.clean_utr(b.utr)
        if u:
            bank_by_utr[u] = b

    settlement_by_id = {s.settlement_id: s for s in settlements}
    for s in settlements:
        u = normalize.clean_utr(s.utr)
        b = bank_by_utr.get(u)
        if u and b is not None and b.transaction_id not in consumed_banks:
            m = matches[s.settlement_id]
            m.bank_id = b.transaction_id
            m.method = "utr"
            m.candidate_ids = [b.transaction_id]
            m.date_delta_days = _date_delta(b, s)
            m.amount_delta = b.credit - s.net_amount
            m.narration_ratio = normalize.best_utr_match_in_narration(b.narration, s.utr)
            consumed_banks.add(b.transaction_id)
            bank_to_settlement[b.transaction_id] = s.settlement_id

    # ---- Pass 2: amount + date, via connected components --------------------- #
    open_settlements = [s for s in settlements if matches[s.settlement_id].bank_id is None]
    open_banks = [b for b in bank_txns if b.transaction_id not in consumed_banks]

    # Build bipartite adjacency (settlement_id <-> bank_id).
    s_adj: dict[str, list[str]] = {s.settlement_id: [] for s in open_settlements}
    b_adj: dict[str, list[str]] = {b.transaction_id: [] for b in open_banks}
    for s in open_settlements:
        for b in open_banks:
            if _within_amount(s.net_amount, b.credit) and 0 <= _date_delta(b, s) <= DATE_TOLERANCE_DAYS:
                s_adj[s.settlement_id].append(b.transaction_id)
                b_adj[b.transaction_id].append(s.settlement_id)

    ambiguous_bank_ids: set[str] = set()
    unknown_bank_ids: set[str] = set()
    visited_s: set[str] = set()
    visited_b: set[str] = set()

    def _component(start_settlement: str) -> tuple[list[str], list[str]]:
        """BFS the bipartite graph from a settlement; return its (settlements, banks)."""
        comp_s: list[str] = []
        comp_b: list[str] = []
        queue = [("s", start_settlement)]
        while queue:
            kind, node = queue.pop()
            if kind == "s":
                if node in visited_s:
                    continue
                visited_s.add(node)
                comp_s.append(node)
                for bid in s_adj[node]:
                    if bid not in visited_b:
                        queue.append(("b", bid))
            else:
                if node in visited_b:
                    continue
                visited_b.add(node)
                comp_b.append(node)
                for sid in b_adj[node]:
                    if sid not in visited_s:
                        queue.append(("s", sid))
        return comp_s, comp_b

    for s in open_settlements:
        sid = s.settlement_id
        if sid in visited_s:
            continue
        comp_s, comp_b = _component(sid)

        if len(comp_s) == 1 and len(comp_b) == 1:
            # clean 1:1 recovery
            settlement = settlement_by_id[comp_s[0]]
            bank_id = comp_b[0]
            bank = next(b for b in open_banks if b.transaction_id == bank_id)
            m = matches[settlement.settlement_id]
            m.bank_id = bank_id
            m.method = "amount_date"
            m.candidate_ids = [bank_id]
            m.date_delta_days = _date_delta(bank, settlement)
            m.amount_delta = bank.credit - settlement.net_amount
            m.narration_ratio = normalize.best_utr_match_in_narration(bank.narration, settlement.utr)
            bank_to_settlement[bank_id] = settlement.settlement_id
        elif len(comp_s) == 1 and len(comp_b) == 0:
            pass  # unmatched settlement -> missing bank credit (left as method="none")
        else:
            # two or more records tangled together with no UTR to disambiguate
            for c_sid in comp_s:
                m = matches[c_sid]
                m.ambiguous = True
                m.candidate_ids = list(comp_b)
                m.method = "none"
            ambiguous_bank_ids.update(comp_b)

    # Banks never visited by any settlement component, and not consumed by UTR,
    # are credits with nothing behind them.
    for b in open_banks:
        if b.transaction_id not in visited_b and b.transaction_id not in ambiguous_bank_ids:
            unknown_bank_ids.add(b.transaction_id)

    return MatchOutcome(
        settlement_matches=matches,
        ambiguous_bank_ids=ambiguous_bank_ids,
        unknown_bank_ids=unknown_bank_ids,
        bank_to_settlement=bank_to_settlement,
    )
