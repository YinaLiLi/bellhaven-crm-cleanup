"""Tests for preparation, matching's first internal step."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.matching.prepare import (  # noqa: E402
    prepare_account, prepare_location, prepare_locations)

RAW_LOCATION = {
    "slug": "bellhaven-of-maplewood", "name": "Bellhaven of Maplewood",
    "address": "210 Orchard Lane\nMaplewood, OH 44280",
    "care_offerings": ["Assisted Living"], "administrator": "Jordan Ellis",
    "phone": "(330) 555-0142", "source_url": "https://example.test/x",
}


def test_prepare_location_splits_and_keeps_raw():
    rec, problems = prepare_location(RAW_LOCATION)
    assert problems == []
    assert rec["street"] == "210 Orchard Lane"
    assert rec["city"] == "Maplewood"
    assert rec["state"] == "OH"
    assert rec["zip"] == "44280"
    assert rec["address_raw"] == RAW_LOCATION["address"]
    assert rec["name_key"] == "bellhaven of maplewood"


def test_prepare_location_quarantines_unsplittable():
    bad = {**RAW_LOCATION, "address": "somewhere out west"}
    prepared, quarantined = prepare_locations([bad])
    assert prepared == []
    assert len(quarantined) == 1
    assert quarantined[0]["problems"]


def test_prepare_account_split_fields_pass_through():
    acct = {"id": "a1", "name": "Bellhaven of X", "street": "1 Main St",
            "city": "Hudson", "state": "oh", "zip": "44236-1234",
            "parent_id": "p1", "status": "Active"}
    out = prepare_account(acct)
    assert out["state"] == "OH"
    assert out["zip"] == "44236"
    assert out["zip4"] == "1234"
    assert out["raw"] is acct


def test_prepare_account_splits_address_block():
    acct = {"id": "a2", "name": "Bellhaven of X",
            "address": "210 Orchard Lane\nMaplewood, OH 44280",
            "parent_id": "p1", "status": "Active"}
    out = prepare_account(acct)
    assert out["street"] == "210 Orchard Lane"
    assert out["city"] == "Maplewood"
    assert out["zip"] == "44280"
