"""Regression tests for scraper fidelity.

The scraper stores the page's own wording. Canonical forms exist
only as comparison keys in the matching layer.

History: the scraper once rewrote street suffixes at storage time
("Orchard Lane" was stored as "Orchard Ln"). The consistency checks
all passed; only an independent page-verbatim check caught it.
These tests pin the fix.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.matching.normalize import street_key  # noqa: E402
from src.scraper.normalize import normalize_record  # noqa: E402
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


def test_street_stored_verbatim():
    rec = normalize_record(parse_detail_page(
        DETAIL_HTML, "https://example.test/communities/bellhaven-of-maplewood"))
    assert rec["street"] == "210 Orchard Lane"


def test_suffix_canonicalization_is_compare_time_only():
    assert street_key("210 Orchard Lane") == street_key("210 Orchard Ln")
    assert street_key("2301 Cleveland Road") == street_key("2301 Cleveland Rd.")
    assert street_key("210 Orchard Lane") != street_key("211 Orchard Lane")
