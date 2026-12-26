"""Turn classifications into reviewable change proposals.

A proposal is the unit the human reviewer approves or rejects. It
carries everything the reviewer needs to decide without opening
another tool:

    id            deterministic hash of (website key, CRM account id,
                  field/rule, proposed value) - deliberately NOT of the
                  run or snapshot, so the same proposal always gets the
                  same id and a re-run recognises it as already decided
    kind          create / update_fields / reparent / chow /
                  mark_duplicate / inactivate
    location      the website record (with source_url as evidence)
    account       the CRM account as it currently stands (or None)
    changes       field-by-field {field: [old, new]}
    evidence      structured dict: snapshot ids, the website value and
                  the CRM value, the per-field comparison results and
                  scores, and the revenue / AR flags when a rule fired
    rule_notes    which brief rule shaped the change (CHOW, duplicate)

Proposals are written to data/proposals.json by the pipeline and read
by the review app. Nothing in this module writes to the CRM.
"""

from __future__ import annotations


def build_proposals(classified: list[dict]) -> list[dict]:
    raise NotImplementedError
