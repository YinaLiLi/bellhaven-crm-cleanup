"""The brief's account-handling rules, as small pure functions.

These are the rules that decide WHAT change is proposed for an account.
They are kept separate from the matcher so each one can be unit-tested
on its own (see tests/test_rules.py).

Duplicate rule (the API has no merge or delete):
    the losing copy gets duplicate_of_account = <surviving account id>
    and status = Inactive; the choice is explained in the note.

CHOW rule (change of ownership - the brief's one SOP):
    when an account needs to move to a different parent, check first:
    if it has revenue history AND outstanding_ar > 0, billing needs
    the old account preserved - do NOT re-parent it. Leave the old
    account exactly as-is, create a NEW account under the correct
    parent, and set chow_current_account on the OLD account to the
    new account's id. If either condition is absent, re-parent
    directly with a PATCH.
"""

from __future__ import annotations


def needs_chow(account: dict) -> bool:
    """True when the CHOW procedure applies to this account."""
    return bool(account.get("lifetime_revenue")) \
        and (account.get("outstanding_ar") or 0) > 0


def plan_reparent(account: dict, correct_parent_id: str) -> dict:
    """Return the change plan for moving an account to a new parent.

    Either {"action": "patch_parent", ...} or
    {"action": "chow", ...} (create new + link from old), per needs_chow.
    """
    raise NotImplementedError


def plan_duplicate(survivor: dict, loser: dict) -> dict:
    """Return the change plan that marks `loser` as a duplicate."""
    raise NotImplementedError
