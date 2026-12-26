"""Turn classifications into reviewable change proposals.

A proposal is the unit the human reviewer approves or rejects. It
carries everything the reviewer needs to decide without opening
another tool:

    id            stable id (location slug + account id + change kind),
                  so a re-run recognises an already-decided proposal
    kind          create / update_fields / reparent / chow /
                  mark_duplicate / inactivate
    location      the website record (with source_url as evidence)
    account       the CRM account as it currently stands (or None)
    changes       field-by-field {field: [old, new]}
    evidence      why the matcher believes this (matched keys, scores)
    rule_notes    which brief rule shaped the change (CHOW, duplicate)

Proposals are written to data/proposals.json by the pipeline and read
by the review app. Nothing in this module writes to the CRM.
"""

from __future__ import annotations


def build_proposals(classified: list[dict]) -> list[dict]:
    raise NotImplementedError
