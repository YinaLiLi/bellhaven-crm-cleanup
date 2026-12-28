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

# Directionals are written both ways ("NW" on the website, "Northwest"
# in the CRM) and can sit before or after the street name, so they are
# canonicalised on every token, not just the last one. The suffix map
# is applied the same way for symmetry. (Found 2026-12-27: "4850 NW
# Sylvania Ave" vs "4850 Northwest Sylvania Avenue" scored a street
# miss and the pair fell out of matching entirely.)
_DIRECTIONAL_MAP = {
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northeast": "ne", "northwest": "nw",
    "southeast": "se", "southwest": "sw",
}

_TOKEN_MAP = {**_SUFFIX_MAP, **_DIRECTIONAL_MAP}


def street_key(street: str | None) -> str | None:
    """Canonical comparison key for a street address."""
    if not street:
        return None
    tokens = re.sub(r"[^a-z0-9 ]", " ", street.lower()).split()
    tokens = [_TOKEN_MAP.get(t, t) for t in tokens]
    return " ".join(tokens) or None


def name_key(name: str | None) -> str | None:
    """Canonical comparison key for a community or account name."""
    if not name:
        return None
    key = re.sub(r"[^a-z0-9 ]", "", name.lower())
    return re.sub(r"\s+", " ", key).strip() or None


def edit_distance(a: str, b: str) -> int:
    """Edit distance between two short strings, where swapping two
    neighbouring characters costs one edit (Damerau-Levenshtein,
    optimal string alignment).

    Used for short typo-prone fields like city names: "Erie" vs
    "Erei" is one edit, "Marion" vs "Maron" is one edit. This is
    the comparison Splink's guidance recommends for such fields
    (a distance of at most 2 counts as similar).
    """
    la, lb = len(a), len(b)
    d = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        d[i][0] = i
    for j in range(lb + 1):
        d[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1,
                          d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] \
                    and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[la][lb]
