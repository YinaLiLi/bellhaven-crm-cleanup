"""Normalization: turn raw parsed values into one canonical shape.

The scraper's job is fidelity: stored values reproduce the page.
Rules here are limited to shapes, never wording:

- Whitespace is collapsed everywhere; empty strings become None.
- State is upper-cased (validation checks it against the USPS list).
- ZIP is kept as a string (leading zeros matter) and split into
  zip5 / zip4 components.
- Street text is stored exactly as printed on the page ("Orchard
  Lane" stays "Orchard Lane"). Canonicalizing street suffixes for
  comparison is the matching layer's job, done at compare time on
  both sides - see src/matching/normalize.py. It never rewrites
  stored data.
- Names keep their original casing (display value) but also get a
  `name_key`: lower-cased, punctuation-stripped form used for
  duplicate detection and matching.
"""

from __future__ import annotations

import re


def _clean(text):
    if text is None:
        return None
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text or None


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
        "street": _clean(rec.get("street")),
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
