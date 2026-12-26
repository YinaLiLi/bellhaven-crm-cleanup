"""Schema validation for one normalized record.

A broken selector does not raise - it returns None and the bad value
would flow downstream silently. The schema is the checkpoint that
notices: every record must pass these checks or it is quarantined
(with its reasons) instead of being stored as if it were good data.
"""

from __future__ import annotations

import re

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI",
    "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI",
    "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC",
    "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT",
    "VT", "VA", "WA", "WV", "WI", "WY", "DC", "PR", "VI", "GU", "AS",
    "MP",
}

_ZIP_RE = re.compile(r"^\d{5}$")
_PHONE_RE = re.compile(r"^\(\d{3}\) \d{3}-\d{4}$")


def validate_record(rec: dict) -> list[str]:
    """Return a list of problems; empty list means the record is valid."""
    problems = []
    if not rec.get("name"):
        problems.append("missing name")
    if not rec.get("street"):
        problems.append("missing street")
    if not rec.get("city"):
        problems.append("missing city")
    if rec.get("state") not in US_STATES:
        problems.append(f"invalid state: {rec.get('state')!r}")
    if not _ZIP_RE.match(rec.get("zip") or ""):
        problems.append(f"invalid zip: {rec.get('zip')!r}")
    if rec.get("zip4") and not re.match(r"^\d{4}$", rec["zip4"]):
        problems.append(f"invalid zip4: {rec.get('zip4')!r}")
    if not rec.get("care_offerings"):
        problems.append("no care offerings")
    if rec.get("phone") and not _PHONE_RE.match(rec["phone"]):
        problems.append(f"unexpected phone format: {rec.get('phone')!r}")
    if not rec.get("source_url"):
        problems.append("missing source_url")
    return problems
