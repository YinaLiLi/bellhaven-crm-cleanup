"""Schema validation for one raw record.

A broken selector does not raise - it returns None and the bad value
would flow downstream silently. The schema is the checkpoint that
notices: a record whose labelled fields did not come off the page is
quarantined (with its reasons) instead of being stored as if it were
good data.

This validates presence only. Format questions (is that ZIP valid for
that state, is the phone shaped like a phone number) are the
responsibility of matching's preparation step - the scraper
preserves, it does not judge formats.
"""

from __future__ import annotations


def validate_record(rec: dict) -> list[str]:
    """Return a list of problems; empty list means the record is valid."""
    problems = []
    if not rec.get("name"):
        problems.append("missing name")
    if not rec.get("address"):
        problems.append("missing address block")
    if not rec.get("care_offerings"):
        problems.append("no care offerings")
    if not rec.get("administrator"):
        problems.append("missing administrator")
    if not rec.get("phone"):
        problems.append("missing phone")
    if not rec.get("source_url"):
        problems.append("missing source_url")
    return problems
