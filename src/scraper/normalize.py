"""Normalization: turn raw parsed values into one canonical shape.

Rules:
- Whitespace is collapsed everywhere; empty strings become None.
- State is upper-cased (validation checks it against the USPS list).
- ZIP is kept as a string (leading zeros matter) and split into
  zip5 / zip4 components.
- Street suffixes are expanded to the USPS standard abbreviation using
  a small explicit table, applied in one direction only
  (e.g. "Street" -> "St", never the reverse), so matching downstream
  compares like with like.
- Names keep their original casing (display value) but also get a
  `name_key`: lower-cased, punctuation-stripped form used for
  duplicate detection and matching.
"""

from __future__ import annotations

import re

_SUFFIX_MAP = {
    "street": "St", "avenue": "Ave", "boulevard": "Blvd", "drive": "Dr",
    "road": "Rd", "lane": "Ln", "court": "Ct", "place": "Pl",
    "circle": "Cir", "highway": "Hwy", "parkway": "Pkwy", "trail": "Trl",
}


def _clean(text):
    if text is None:
        return None
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text or None


def _normalize_street(street):
    street = _clean(street)
    if not street:
        return None
    tokens = street.split(" ")
    last = tokens[-1].strip(".").lower()
    if last in _SUFFIX_MAP:
        tokens[-1] = _SUFFIX_MAP[last]
    return " ".join(tokens)


def _name_key(name):
    if not name:
        return None
    key = re.sub(r"[^a-z0-9 ]", "", name.lower())
    return re.sub(r"\s+", " ", key).strip()


def normalize_record(rec: dict) -> dict:
    zip_raw = _clean(rec.get("zip")) or ""
    zip5 = zip_raw[:5] if zip_raw else None
    zip4 = zip_raw[6:10] if len(zip_raw) == 10 and zip_raw[5] == "-" else None
    care = rec.get("care_offerings") or []
    return {
        "slug": rec.get("slug"),
        "name": _clean(rec.get("name")),
        "name_key": _name_key(rec.get("name")),
        "street": _normalize_street(rec.get("street")),
        "city": _clean(rec.get("city")),
        "state": (_clean(rec.get("state")) or "").upper() or None,
        "zip": zip5,
        "zip4": zip4,
        "address_raw": _clean(rec.get("address_raw")),
        "care_offerings": sorted({_clean(c) for c in care if _clean(c)}),
        "administrator": _clean(rec.get("administrator")),
        "phone": _clean(rec.get("phone")),
        "source_url": rec.get("source_url"),
    }
