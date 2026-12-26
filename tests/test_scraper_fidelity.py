"""Regression tests for the scraper/preparation boundary.

The scraper preserves the page: composite blocks are stored whole,
wording is never rewritten. Splitting and canonical forms belong to
the preparation step inside matching, and to compare-time keys.

History: the scraper once rewrote street suffixes at storage time
("Orchard Lane" stored as "Orchard Ln"), then split and reshaped
values inside the scraper at all. Both were fidelity bugs that the
consistency checks could not see; only a page-verbatim check caught
them. These tests pin the boundary.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.matching.prepare import split_address  # noqa: E402
from src.matching.normalize import street_key  # noqa: E402
from src.scraper.parse import parse_detail_page  # noqa: E402

DETAIL_HTML = """
<html><body>
<h1>Bellhaven of Maplewood</h1>
<dl class="detail">
  <dt>Address</dt><dd>210 Orchard Lane<br>Maplewood, OH 44280</dd>
  <dt>Care Offerings</dt><dd><span class="badge">Assisted Living</span></dd>
  <dt>Administrator</dt><dd>Jordan Ellis</dd>
  <dt>Phone</dt><dd>(330) 555-0142</dd>
</dl>
</body></html>
"""


def test_scraper_stores_address_block_whole():
    rec = parse_detail_page(
        DETAIL_HTML, "https://example.test/communities/bellhaven-of-maplewood")
    assert rec["address"] == "210 Orchard Lane\nMaplewood, OH 44280"
    # No split columns exist at the scraper stage.
    assert "street" not in rec and "zip" not in rec


def test_preparation_splits_the_block():
    parts = split_address("210 Orchard Lane\nMaplewood, OH 44280")
    assert parts == {"street": "210 Orchard Lane", "city": "Maplewood",
                     "state": "OH", "zip": "44280", "zip4": None}


def test_suffix_canonicalization_is_compare_time_only():
    assert street_key("210 Orchard Lane") == street_key("210 Orchard Ln")
    assert street_key("2301 Cleveland Road") == street_key("2301 Cleveland Rd.")
    assert street_key("210 Orchard Lane") != street_key("211 Orchard Lane")
