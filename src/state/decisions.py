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
"""

from __future__ import annotations


def load_decisions() -> dict:
    raise NotImplementedError


def record_decision(proposal_id: str, decision: str) -> None:
    raise NotImplementedError


def filter_undecided(proposals: list[dict], decisions: dict) -> list[dict]:
    raise NotImplementedError
