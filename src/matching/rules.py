"""The brief's account-handling rules, as small pure functions.

These are the rules that decide WHAT change is proposed for an account.
They are kept separate from the matcher so each one can be unit-tested
on its own (see tests/test_rules.py). They take plain dicts (raw CRM
accounts, or prepared ones - the fields they read are the same) and
return a plan dict; they never touch the API.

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

# Fields that identify the facility itself; a CHOW replacement account
# carries these over from the old account.
_FACILITY_FIELDS = ("name", "street", "city", "state", "zip")


def needs_chow(account: dict) -> bool:
    """True when the CHOW procedure applies to this account."""
    return bool(account.get("lifetime_revenue")) \
        and (account.get("outstanding_ar") or 0) > 0


def plan_reparent(account: dict, correct_parent_id: str,
                  location: dict | None = None) -> dict:
    """Return the change plan for moving an account to a new parent.

    Either {"action": "patch_parent", ...} or
    {"action": "chow", ...} (create new + link from old), per needs_chow.

    The CHOW replacement account describes the facility as the
    WEBSITE lists it today (name, address, phone, care type): the
    old account is preserved untouched for billing, so every
    correction lands on the new account, never on the old one.
    """
    if needs_chow(account):
        if location:
            offerings = location.get("care_offerings") or []
            new_account = {
                "name": location.get("name"),
                "street": location.get("street"),
                "city": location.get("city"),
                "state": location.get("state"),
                "zip": location.get("zip"),
                "phone": location.get("phone") or "",
                "care_type": offerings[0] if offerings else "",
            }
        else:
            new_account = {k: account.get(k) for k in _FACILITY_FIELDS}
        new_account.update({
            "parent_id": correct_parent_id,
            "status": account.get("status") or "Active",
            "note": (
                "Created by CRM cleanup (CHOW): this facility's account "
                f"moved from parent {account.get('parent_id')} to "
                f"{correct_parent_id}. The previous account "
                f"({account.get('id')}) has revenue history and "
                "outstanding AR, so it is preserved for billing and "
                "points here via chow_current_account."),
            "lifetime_revenue": 0,
            "outstanding_ar": 0,
            "duplicate_of_account": None,
            "chow_current_account": None,
        })
        return {
            "action": "chow",
            "reason": ("account has revenue history and outstanding "
                       "AR > 0, so the brief's CHOW rule applies: the "
                       "old account is preserved, a new account is "
                       "created under the correct parent, and the old "
                       "account links to it via chow_current_account"),
            "create": new_account,
            # The new account's id exists only after creation; the
            # review app fills it in at apply time.
            "patch_old": {"chow_current_account": None},
        }
    return {
        "action": "patch_parent",
        "reason": ("no revenue history with outstanding AR, so the "
                   "account can move to the correct parent directly"),
        "patch": {"parent_id": correct_parent_id},
    }


def plan_duplicate(survivor: dict, loser: dict) -> dict:
    """Return the change plan that marks `loser` as a duplicate.

    The API has no merge or delete, so the losing copy is pointed at
    the survivor via duplicate_of_account and set Inactive. The
    survivor is not modified.
    """
    return {
        "action": "mark_duplicate",
        "reason": ("the CRM holds two accounts for the same facility; "
                   "the API has no merge/delete, so the losing copy "
                   "is marked as a duplicate of the survivor and "
                   "inactivated"),
        "patch": {
            "duplicate_of_account": survivor.get("id"),
            "status": "Inactive",
            "note": (
                "Marked duplicate of account "
                f"{survivor.get('id')} ({survivor.get('name')}) by CRM "
                "cleanup: same facility, same address. The surviving "
                "account carries the history; this copy is inactivated "
                "because the API has no merge or delete."),
        },
    }
