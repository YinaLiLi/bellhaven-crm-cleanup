"""Unit tests for the brief's account-handling rules.

CHOW rule (src/matching/rules.py::needs_chow)
- revenue history AND outstanding AR > 0        -> CHOW applies
- revenue history but AR == 0                   -> direct re-parent
- no revenue history but AR > 0                 -> direct re-parent
- neither                                       -> direct re-parent

Duplicate rule
- loser gets duplicate_of_account = survivor id and status Inactive
- survivor is untouched

Re-parent plan
- CHOW plan creates the new account under the correct parent and
  sets chow_current_account on the OLD account; the old account's
  other fields are left exactly as-is
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.matching.rules import needs_chow, plan_duplicate, plan_reparent  # noqa: E402

ACCOUNT = {
    "id": "acct-1", "name": "Bellhaven of Wooster",
    "street": "2301 Cleveland Road", "city": "Wooster", "state": "OH",
    "zip": "44691", "parent_id": "sunrise-hq", "status": "Active",
    "note": "", "lifetime_revenue": 0, "outstanding_ar": 0,
    "duplicate_of_account": None, "chow_current_account": None,
}


def test_chow_needs_revenue_and_ar():
    assert needs_chow({**ACCOUNT, "lifetime_revenue": 100,
                       "outstanding_ar": 5})
    assert not needs_chow({**ACCOUNT, "lifetime_revenue": 100,
                           "outstanding_ar": 0})
    assert not needs_chow({**ACCOUNT, "lifetime_revenue": 0,
                           "outstanding_ar": 5})
    assert not needs_chow({**ACCOUNT, "lifetime_revenue": 0,
                           "outstanding_ar": 0})
    assert not needs_chow({**ACCOUNT, "lifetime_revenue": None,
                           "outstanding_ar": None})


def test_reparent_direct_when_no_chow():
    plan = plan_reparent({**ACCOUNT, "lifetime_revenue": 100,
                          "outstanding_ar": 0}, "bellhaven-hq")
    assert plan["action"] == "patch_parent"
    assert plan["patch"] == {"parent_id": "bellhaven-hq"}


def test_reparent_chow_creates_new_and_links_old():
    old = {**ACCOUNT, "lifetime_revenue": 120000, "outstanding_ar": 3400}
    plan = plan_reparent(old, "bellhaven-hq")
    assert plan["action"] == "chow"
    new = plan["create"]
    # The new account carries the facility identity, under the
    # correct parent, with a clean billing slate.
    assert new["parent_id"] == "bellhaven-hq"
    assert new["name"] == old["name"]
    assert new["street"] == old["street"]
    assert new["zip"] == old["zip"]
    assert new["lifetime_revenue"] == 0
    assert new["outstanding_ar"] == 0
    # The old account is patched ONLY with the link to the new one;
    # its parent and billing fields are left exactly as-is.
    assert plan["patch_old"] == {"chow_current_account": None}


def test_duplicate_plan_marks_loser_only():
    survivor = {**ACCOUNT, "id": "acct-1"}
    loser = {**ACCOUNT, "id": "acct-2", "name": "Bellhaven of Wooster (old)"}
    plan = plan_duplicate(survivor, loser)
    assert plan["action"] == "mark_duplicate"
    assert plan["patch"]["duplicate_of_account"] == "acct-1"
    assert plan["patch"]["status"] == "Inactive"
    assert "acct-1" in plan["patch"]["note"]
