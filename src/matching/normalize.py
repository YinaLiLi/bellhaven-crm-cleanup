"""Comparison keys for matching.

These functions exist so two writings of the same address compare
equal: "210 Orchard Lane" (website) vs "210 Orchard Ln" (CRM).
They are applied at comparison time only, to BOTH sides, and the
result is never stored - stored data always keeps the source's own
wording. (This table used to live in the scraper, where it rewrote
stored streets; evaluation caught that as a fidelity bug and it was
moved here.)
"""

from __future__ import annotations

import re

_SUFFIX_MAP = {
    "street": "st", "avenue": "ave", "boulevard": "blvd", "drive": "dr",
    "road": "rd", "lane": "ln", "court": "ct", "place": "pl",
    "circle": "cir", "highway": "hwy", "parkway": "pkwy", "trail": "trl",
}


def street_key(street: str | None) -> str | None:
    """Canonical comparison key for a street address."""
    if not street:
        return None
    tokens = re.sub(r"[^a-z0-9 ]", " ", street.lower()).split()
    if tokens and tokens[-1] in _SUFFIX_MAP:
        tokens[-1] = _SUFFIX_MAP[tokens[-1]]
    return " ".join(tokens) or None


def name_key(name: str | None) -> str | None:
    """Canonical comparison key for a community or account name."""
    if not name:
        return None
    key = re.sub(r"[^a-z0-9 ]", "", name.lower())
    return re.sub(r"\s+", " ", key).strip() or None
