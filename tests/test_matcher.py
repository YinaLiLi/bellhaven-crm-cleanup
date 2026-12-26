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

PARENT = {"id": "bellhaven-hq", "name": "Bellhaven Senior Living",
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
            "state": "OH", "zip": "44280", "parent_id": "bellhaven-hq",
            "status": "Active", "note": "", "lifetime_revenue": 0,
            "outstanding_ar": 0, "duplicate_of_account": None,
            "chow_current_account": None}
    base.update(overrides)
    return prepare_account(base)


def _run(locations, accounts):
    classified = matcher.match(locations, accounts)
    return classified, proposals_mod.build_proposals(classified)


def _kinds(props):
    return sorted(p["kind"] for p in props)


def test_clean_match_proposes_nothing():
    classified, props = _run([_loc()], [_acct(), prepare_account(PARENT)])
    assert [c["class"] for c in classified] == ["matched_clean"]
    assert props == []


def test_outdated_name_is_a_field_fix():
    _, props = _run([_loc()], [
        _acct(name="Maplewood Senior Living"),
        prepare_account(PARENT)])
    assert _kinds(props) == ["update_fields"]
    assert props[0]["changes"]["name"] == [
        "Maplewood Senior Living", "Bellhaven of Maplewood"]


def test_wrong_parent_without_billing_history_repairs_directly():
    _, props = _run([_loc()], [
        _acct(parent_id="sunrise-hq"), prepare_account(PARENT),
        _acct(id="sunrise-hq", name="Sunrise Senior Living",
              parent_id=None)])
    assert _kinds(props) == ["reparent"]
    assert props[0]["changes"]["parent_id"] == [
        "sunrise-hq", "bellhaven-hq"]


def test_wrong_parent_with_revenue_and_ar_uses_chow():
    _, props = _run([_loc()], [
        _acct(parent_id="sunrise-hq", lifetime_revenue=120000,
              outstanding_ar=3400),
        prepare_account(PARENT),
        _acct(id="sunrise-hq", name="Sunrise Senior Living",
              parent_id=None)])
    assert _kinds(props) == ["chow"]
    assert props[0]["create_fields"]["parent_id"] == "bellhaven-hq"
    assert props[0]["create_fields"]["name"] == "Bellhaven of Maplewood"


def test_location_without_account_is_a_create():
    _, props = _run([_loc()], [prepare_account(PARENT)])
    assert _kinds(props) == ["create"]
    assert props[0]["create_fields"]["parent_id"] == "bellhaven-hq"
    assert props[0]["create_fields"]["zip"] == "44280"


def test_bellhaven_account_off_website_is_an_inactivate():
    ghost = _acct(id="acct-9", name="Bellhaven of Springfield",
                  street="1200 Main St", city="Springfield",
                  zip="45502")
    _, props = _run([_loc()], [
        _acct(), ghost, prepare_account(PARENT)])
    assert _kinds(props) == ["inactivate"]
    assert props[0]["account_id"] == "acct-9"


def test_duplicate_copy_is_marked_not_merged():
    copy = _acct(id="acct-2", name="Bellhaven of Maplewood (old record)")
    _, props = _run([_loc()], [
        _acct(lifetime_revenue=5000), copy, prepare_account(PARENT)])
    assert _kinds(props) == ["mark_duplicate"]
    assert props[0]["account_id"] == "acct-2"
    assert props[0]["changes"]["duplicate_of_account"] == [None, "acct-1"]
    assert props[0]["changes"]["status"][1] == "Inactive"


def test_other_operators_account_is_ignored():
    other = _acct(id="acct-7", name="Sunrise of Maplewood",
                  street="900 Other Rd", parent_id="sunrise-hq")
    classified, props = _run([_loc()], [
        _acct(), other, prepare_account(PARENT),
        _acct(id="sunrise-hq", name="Sunrise Senior Living",
              parent_id=None)])
    assert _kinds(props) == []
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
