"""The decisions store - the memory that makes re-runs idempotent.

Stored in data/decisions.json, keyed by proposal id:

    {proposal_id: {"decision": "approved" | "rejected",
                   "decided_at": iso timestamp,
                   "applied": true | false,
                   "crm_result": {...} (what the API returned)}}

Rules the rest of the system relies on:
- A proposal whose id is already decided is never proposed again.
- An approved proposal is applied to the CRM exactly once; the
  `applied` flag is set only after the API confirms the write.
- If the underlying data changes enough to alter a proposal's
  changes, its id changes too - it becomes a new proposal and the
  reviewer sees it again. Nothing is silently auto-applied.
- The store is append-only: decisions are never edited or deleted,
  so the full history of what was decided, when, and what the API
  returned is always reconstructable.
- Applying is read-check-write: immediately before a write, the
  account is re-read. If it already equals the proposed end state,
  the write is skipped (idempotent). If it differs from BOTH the
  value the proposal was based on and the proposed value, someone
  else changed it - the apply aborts and flags it as drifted
  instead of overwriting. This is the client-side equivalent of
  an idempotency key (the pattern Stripe documents for exactly-once
  effect), needed because the CRM API offers no idempotency support.
"""

from __future__ import annotations


def load_decisions() -> dict:
    raise NotImplementedError


def record_decision(proposal_id: str, decision: str) -> None:
    raise NotImplementedError


def filter_undecided(proposals: list[dict], decisions: dict) -> list[dict]:
    raise NotImplementedError
