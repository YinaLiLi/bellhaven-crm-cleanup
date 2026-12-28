"""Tests for the matcher: classification and proposal kinds.

Small synthetic fixtures, one per case the brief cares about. The
full 34-location check against labelled data lives in the Step 2
evaluation (src/evaluate_matching.py).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.matching import matcher, proposals as proposals_mod  # noqa: E402
from src.matching.prepare import prepare_account, prepare_location  # noqa: E402

PARENT = {"id": matcher.PARENT_ACCOUNT_ID, "name": "Bellhaven Senior Living",
          "street": "400 Bellhaven Way", "city": "Columbus",
          "state": "OH", "zip": "43215", "parent_id": None,
          "status": "Active", "note": "", "lifetime_revenue": 0,
          "outstanding_ar": 0, "duplicate_of_account": None,
          "chow_current_account": None}

LOC_RAW = {"slug": "bellhaven-of-maplewood",
           "name": "Bellhaven of Maplewood",
           "address": "210 Orchard Lane\nMaplewood, OH 44280",
           "care_offerings": ["Assisted Living"], "administrator": "J E",
           "phone": "(330) 555-0142", "source_url": "https://x.test/m"}


def _loc(raw=LOC_RAW):
    rec, problems = prepare_location(raw)
    assert not problems
    return rec


def _acct(**overrides):
    base = {"id": "acct-1", "name": "Bellhaven of Maplewood",
            "street": "210 Orchard Lane", "city": "Maplewood",
            "state": "OH", "zip": "44280", "parent_id": matcher.PARENT_ACCOUNT_ID,
            "status": "Active", "note": "", "lifetime_revenue": 0,
            "outstanding_ar": 0, "duplicate_of_account": None,
            "chow_current_account": None}
    base.update(overrides)
    return prepare_account(base)


def _run(locations, accounts):
    classified = matcher.match(locations, accounts)
    return classified, proposals_mod.build_proposals(classified)


def _problems(props):
    return sorted(p["problem"] for p in props)


def _update_set(p):
    merged = {}
    for a in p["actions"]:
        if a["op"] == "update":
            merged.update(a["set"])
    return merged


def _create_fields(p):
    for a in p["actions"]:
        if a["op"] == "create":
            return a["fields"]
    return {}


def test_clean_match_proposes_nothing():
    classified, props = _run([_loc()], [_acct(), prepare_account(PARENT)])
    assert [c["class"] for c in classified] == ["matched_clean"]
    assert props == []


def test_outdated_name_is_a_field_fix():
    _, props = _run([_loc()], [
        _acct(name="Maplewood Senior Living"),
        prepare_account(PARENT)])
    assert _problems(props) == ["needs_fix"]
    assert _update_set(props[0])["name"] == [
        "Maplewood Senior Living", "Bellhaven of Maplewood"]


def test_wrong_parent_without_billing_history_repairs_directly():
    _, props = _run([_loc()], [
        _acct(parent_id="sunrise-hq"), prepare_account(PARENT),
        _acct(id="sunrise-hq", name="Sunrise Senior Living",
              parent_id=None)])
    assert _problems(props) == ["needs_fix"]
    # A direct re-parent is a single update of parent_id - no create.
    assert [a["op"] for a in props[0]["actions"]] == ["update"]
    assert _update_set(props[0])["parent_id"] == [
        "sunrise-hq", matcher.PARENT_ACCOUNT_ID]


def test_wrong_parent_with_revenue_and_ar_uses_chow():
    _, props = _run([_loc()], [
        _acct(parent_id="sunrise-hq", lifetime_revenue=120000,
              outstanding_ar=3400),
        prepare_account(PARENT),
        _acct(id="sunrise-hq", name="Sunrise Senior Living",
              parent_id=None)])
    assert _problems(props) == ["needs_fix"]
    # CHOW is two actions, in order: create the replacement under the
    # correct parent, then link the old account to it. The old
    # account's parent_id is never an update target.
    assert [a["op"] for a in props[0]["actions"]] == ["create", "update"]
    assert _create_fields(props[0])["parent_id"] == matcher.PARENT_ACCOUNT_ID
    assert _create_fields(props[0])["name"] == "Bellhaven of Maplewood"
    link = _update_set(props[0])
    assert set(link) == {"chow_current_account"}
    assert link["chow_current_account"][1] == "$created"


def test_field_fix_and_parent_fix_are_separate_proposals():
    # One facility, two problems: the reviewer must be able to
    # approve the rename and reject the re-parent, or vice versa.
    _, props = _run([_loc()], [
        _acct(name="Maplewood Senior Living", parent_id="sunrise-hq"),
        prepare_account(PARENT),
        _acct(id="sunrise-hq", name="Sunrise Senior Living",
              parent_id=None)])
    assert _problems(props) == ["needs_fix", "needs_fix"]
    sets = sorted(tuple(sorted(_update_set(p))) for p in props)
    assert sets == [("name",), ("parent_id",)]


def test_location_without_account_is_a_create():
    _, props = _run([_loc()], [prepare_account(PARENT)])
    assert _problems(props) == ["missing_in_crm"]
    assert _create_fields(props[0])["parent_id"] == matcher.PARENT_ACCOUNT_ID
    assert _create_fields(props[0])["zip"] == "44280"


def test_bellhaven_account_off_website_is_an_inactivate():
    ghost = _acct(id="acct-9", name="Bellhaven of Springfield",
                  street="1200 Main St", city="Springfield",
                  zip="45502")
    _, props = _run([_loc()], [
        _acct(), ghost, prepare_account(PARENT)])
    assert _problems(props) == ["not_on_website"]
    assert props[0]["match"]["account_id"] == "acct-9"
    # Inactivation is an update of the status field; there is no
    # delete action.
    assert _update_set(props[0])["status"][1] == "Inactive"


def test_duplicate_copy_is_marked_not_merged():
    copy = _acct(id="acct-2", name="Bellhaven of Maplewood (old record)")
    _, props = _run([_loc()], [
        _acct(lifetime_revenue=5000), copy, prepare_account(PARENT)])
    dups = [p for p in props if p["problem"] == "duplicate"]
    assert len(dups) == 1
    assert dups[0]["match"]["account_id"] == "acct-2"
    assert _update_set(dups[0])["duplicate_of_account"] == [None, "acct-1"]
    assert _update_set(dups[0])["status"][1] == "Inactive"
    # anything else is the loser's own would-be fix, tagged as such
    assert all(p.get("dup_link") == "dup-acct-2"
               for p in props if p["problem"] != "duplicate")


def test_same_address_different_parent_is_not_a_duplicate():
    # Another operator's account at the same street + ZIP is the
    # residue of a parent move, not a duplicate of the Bellhaven
    # account: no proposal may touch it.
    twin = _acct(id="acct-2", name="Sunrise of Maplewood",
                 parent_id="sunrise-hq")
    _, props = _run([_loc()], [
        _acct(), twin, prepare_account(PARENT),
        _acct(id="sunrise-hq", name="Sunrise Senior Living",
              parent_id=None)])
    assert props == []


def test_other_operators_account_is_ignored():
    other = _acct(id="acct-7", name="Sunrise of Maplewood",
                  street="900 Other Rd", parent_id="sunrise-hq")
    classified, props = _run([_loc()], [
        _acct(), other, prepare_account(PARENT),
        _acct(id="sunrise-hq", name="Sunrise Senior Living",
              parent_id=None)])
    assert _problems(props) == []
    assert all(c["account"] is None or c["account"]["id"] != "acct-7"
               for c in classified if c["class"] == "crm_only")


def test_city_outcome_tolerates_typos():
    loc = _loc()
    assert matcher.compare_fields(
        loc, _acct())["city"] == "match"
    # One swapped pair of letters ("Maplewood" -> "Maplewodo").
    assert matcher.compare_fields(
        loc, _acct(city="Maplewodo"))["city"] == "close"
    # One dropped letter.
    assert matcher.compare_fields(
        loc, _acct(city="Maplewod"))["city"] == "close"
    # A different city is a miss, not a close call.
    assert matcher.compare_fields(
        loc, _acct(city="Toledo"))["city"] == "miss"


def test_proposal_ids_are_deterministic():
    _, first = _run([_loc()], [prepare_account(PARENT)])
    _, second = _run([_loc()], [prepare_account(PARENT)])
    assert [p["id"] for p in first] == [p["id"] for p in second]


def _contact(name, title="Administrator", cid="ct-1", acct="acct-1"):
    return {"contact_id": cid, "account_id": acct, "name": name,
            "title": title, "email": "", "phone": "", "is_active": True}


def test_contact_agreement_proposes_nothing():
    classified, _ = _run([_loc()], [_acct(), prepare_account(PARENT)])
    props = proposals_mod.build_proposals(classified, [_contact("J E")])
    assert props == []


def test_contact_name_mismatch_replaces_never_renames():
    classified, _ = _run([_loc()], [_acct(), prepare_account(PARENT)])
    props = proposals_mod.build_proposals(
        classified, [_contact("Someone Else")])
    assert len(props) == 1
    p = props[0]
    assert p["problem"] == "needs_fix"
    assert [a["op"] for a in p["actions"]] == [
        "update_contact", "create_contact"]
    retire, create = p["actions"]
    assert retire["contact_id"] == "ct-1"
    assert retire["set"] == {"is_active": [True, False]}
    assert create["fields"]["name"] == "J E"
    assert create["fields"]["title"] == "Administrator"


def test_phone_difference_is_its_own_proposal():
    acct = _acct()
    acct["raw"]["phone"] = "(330) 555-9999"
    classified, _ = _run([_loc()], [acct, prepare_account(PARENT)])
    props = proposals_mod.build_proposals(classified, [])
    phone_props = [p for p in props
                   if any(a["op"] == "update"
                          and "phone" in a["set"]
                          for a in p["actions"])]
    assert len(phone_props) == 1
    assert _update_set(phone_props[0])["phone"] == [
        "(330) 555-9999", "(330) 555-0142"]


def test_missing_administrator_contact_is_a_create_proposal():
    classified, _ = _run([_loc()], [_acct(), prepare_account(PARENT)])
    nursing = _contact("X Y", title="Director of Nursing")
    props = proposals_mod.build_proposals(classified, [nursing])
    assert len(props) == 1
    action = props[0]["actions"][0]
    assert action["op"] == "create_contact"
    assert action["fields"]["name"] == "J E"
    assert action["fields"]["title"] == "Administrator"
    assert action["fields"]["account_id"] == "acct-1"


def test_chow_contact_is_created_on_the_new_account():
    acct = _acct(parent_id="other-parent", lifetime_revenue=5000,
                 outstanding_ar=100)
    classified, _ = _run([_loc()], [acct, prepare_account(PARENT)])
    props = proposals_mod.build_proposals(classified, [])
    assert len(props) == 1
    p = props[0]
    assert [a["op"] for a in p["actions"]] == [
        "create", "update", "create_contact"]
    cc = p["actions"][2]
    assert cc["fields"]["account_id"] == "$created"
    assert cc["fields"]["name"] == "J E"
    assert cc["fields"]["title"] == "Administrator"


def test_inactive_account_on_website_is_reactivated():
    """A facility live on the website whose CRM account is Inactive
    (e.g. a leftover a reset inactivated) gets a reactivate proposal:
    the fields all agree, so without it the match would sit silently
    on a dead account."""
    classified, props = _run(
        [_loc()], [_acct(status="Inactive"), prepare_account(PARENT)])
    assert [c["class"] for c in classified] == ["matched_clean"]
    assert _problems(props) == ["needs_fix"]
    assert _update_set(props[0]) == {"status": ["Inactive", "Active"]}


def test_active_wins_over_identical_inactive():
    """Two records for one facility, one Inactive (smaller id) and
    one Active: the Active one is the current account. The Inactive
    one must never be reactivated at its expense, and the Active one
    must never be proposed as the duplicate."""
    classified, props = _run(
        [_loc()],
        [_acct(id="acct-a", status="Inactive"),
         _acct(id="acct-b", status="Active"),
         prepare_account(PARENT)])
    for p in props:
        sets = _update_set(p)
        assert sets.get("status") != ["Inactive", "Active"]
        assert not (p["match"].get("account_id") == "acct-b"
                    and p["problem"] == "duplicate")


def test_marked_duplicate_never_competes():
    """An account already marked duplicate_of the Active record is
    history: it is not reactivated, and the Active record is not
    proposed as ITS duplicate (no reference cycle)."""
    classified, props = _run(
        [_loc()],
        [_acct(id="acct-a", status="Inactive",
               duplicate_of_account="acct-b"),
         _acct(id="acct-b", status="Active"),
         prepare_account(PARENT)])
    assert props == []


def test_completed_chow_is_stable_on_rerun():
    """After a CHOW completes, a rerun proposes nothing: the old
    account (chow link set) is preserved history, and the new
    account it points at matches the website location."""
    other = _acct(id="sunrise-hq", name="Sunrise Senior Living",
                  parent_id=None)
    old = _acct(id="acct-a", parent_id="sunrise-hq",
                lifetime_revenue=100, outstanding_ar=3,
                chow_current_account="acct-b")
    new = _acct(id="acct-b", status="Active")
    classified, props = _run(
        [_loc()], [old, new, prepare_account(PARENT), other])
    assert props == []


def test_missing_parent_aborts_matching():
    """Without the Bellhaven parent in the snapshot, matching stops
    instead of proposing parent_id -> None changes."""
    import pytest
    with pytest.raises(ValueError):
        matcher.match([_loc()], [_acct(parent_id="sunrise-hq")])


def test_same_address_different_name_is_not_a_duplicate():
    """Two different facilities can share one address under one
    parent (a campus). Same street + ZIP + parent but a different
    name is NOT a duplicate: the name is part of the duplicate key."""
    classified, props = _run(
        [_loc()],
        [_acct(),
         _acct(id="acct-2", name="Maplewood Care Annex"),
         prepare_account(PARENT)])
    assert all(p["problem"] != "duplicate" for p in props)


def test_billing_copy_survives_duplicate_over_website_match():
    """Duplicate survival: an account with revenue AND outstanding
    AR outranks the copy the website matched. The website-matched
    copy is the one proposed as the duplicate."""
    copy = _acct(id="acct-2", lifetime_revenue=100, outstanding_ar=5)
    _, props = _run([_loc()], [_acct(), copy, prepare_account(PARENT)])
    assert _problems(props) == ["duplicate"]
    assert props[0]["match"]["account_id"] == "acct-1"
    assert _update_set(props[0])["duplicate_of_account"] == [None, "acct-2"]


def test_two_billing_copies_are_flagged_not_inactivated():
    """Two duplicate copies BOTH carrying revenue and outstanding AR
    cannot be decided automatically: no duplicate proposal, no
    inactivation - each is flagged needs_review with no actions."""
    a = _acct(lifetime_revenue=100, outstanding_ar=5)
    b = _acct(id="acct-2", lifetime_revenue=200, outstanding_ar=9)
    _, props = _run([_loc()], [a, b, prepare_account(PARENT)])
    assert _problems(props) == ["needs_review", "needs_review"]
    assert all(p["actions"] == [] for p in props)


def test_duplicate_loser_carries_its_own_fixes():
    """Duplicate overlaps other classifications: the copy proposed
    as the duplicate ALSO gets the fixes it would need if it were
    kept instead (here a phone fix), tagged for its page and card."""
    copy = _acct(id="acct-2", phone="(330) 383-5991")
    _, props = _run([_loc()], [_acct(), copy, prepare_account(PARENT)])
    tagged = [p for p in props if p.get("dup_link") == "dup-acct-2"]
    assert tagged and all(p["for_account"] == "acct-2" for p in tagged)
    sets = [_update_set(p) for p in tagged]
    assert any(s.get("phone") == ["(330) 383-5991", "(330) 555-0142"]
               for s in sets)


def test_duplicate_survivor_fixes_are_tagged_too():
    """The surviving copy's own fixes are tagged to the duplicate
    page as well: which fixes are live depends on the version the
    reviewer selects."""
    main = _acct(city="Wrong City")
    copy = _acct(id="acct-2", city="Wrong City")
    _, props = _run([_loc()], [main, copy, prepare_account(PARENT)])
    tagged = [p for p in props
              if p.get("dup_link") == "dup-acct-2"
              and p["for_account"] == "acct-1"]
    assert tagged
    assert any("city" in _update_set(p) for p in tagged)
