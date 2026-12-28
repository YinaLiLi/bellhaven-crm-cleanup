"""The decisions store - the memory that makes re-runs idempotent.

The store is an append-only event log on disk
(data/decisions.json): one JSON list, one entry per decision, never
edited or deleted:

    {"proposal_id": ..., "decision": "approved" | "rejected",
     "decided_at": iso timestamp, "applied": true | false,
     "crm_result": {...} (what the API returned, when applied)}

load_decisions() folds the log into the current state per proposal:

    {proposal_id: {"decision": ..., "decided_at": ...,
                   "applied": ..., "crm_result": ...}}

Rules the rest of the system relies on:
- A proposal whose id is already decided is never proposed again.
- An approved proposal is applied to the CRM exactly once; the
  `applied` flag is set only after the API confirms the write.
- If the underlying data changes enough to alter a proposal's
  changes, its id changes too - it becomes a new proposal and the
  reviewer sees it again. Nothing is silently auto-applied.
- Applying is read-check-write (see src/review/app.py): immediately
  before a write, the account is re-read; if it already equals the
  proposed end state the write is skipped, and if it has drifted
  from both the snapshot value and the proposed value the apply
  aborts instead of overwriting. This is the client-side equivalent
  of an idempotency key (the pattern Stripe documents for
  exactly-once effect), needed because the CRM API offers no
  idempotency support.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ..scraper import config


def _path(path: Path | None) -> Path:
    return path or config.DECISIONS_JSON


def _load_events(path: Path | None) -> list[dict]:
    p = _path(path)
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8"))


def load_decisions(path: Path | None = None) -> dict:
    """Fold the event log into {proposal_id: latest decision state}."""
    decisions: dict = {}
    for event in _load_events(path):
        decisions[event["proposal_id"]] = {
            "decision": event["decision"],
            "decided_at": event["decided_at"],
            "applied": event.get("applied", False),
            "crm_result": event.get("crm_result"),
        }
    return decisions


def record_decision(proposal_id: str, decision: str,
                    applied: bool = False, crm_result: dict | None = None,
                    path: Path | None = None) -> None:
    """Append one decision event. Existing events are never touched."""
    if decision not in ("approved", "rejected"):
        raise ValueError(f"unknown decision: {decision!r}")
    p = _path(path)
    events = _load_events(path)
    events.append({
        "proposal_id": proposal_id,
        "decision": decision,
        "decided_at": datetime.now(timezone.utc).isoformat(),
        "applied": applied,
        "crm_result": crm_result,
    })
    p.write_text(json.dumps(events, indent=2, sort_keys=True) + "\n",
                 encoding="utf-8")


def is_decided(proposal_id: str, decisions: dict) -> bool:
    return proposal_id in decisions


def filter_undecided(proposals: list[dict], decisions: dict) -> list[dict]:
    """Drop every proposal whose id already has a decision."""
    return [p for p in proposals if p["id"] not in decisions]


def clear_decisions(path: Path | None = None) -> None:
    """Reset-only: empty the log so every proposal is open again.

    The log is append-only in normal operation; clearing is the
    deliberate counterpart of resetting the CRM itself to its
    original state (tools/reset_crm.py), after which the old
    decisions no longer describe the data.
    """
    _path(path).write_text("[]\n", encoding="utf-8")
