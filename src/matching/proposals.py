"""Turn classifications into reviewable change proposals.

A proposal is the unit the human reviewer approves or rejects. It
carries everything the reviewer needs to decide without opening
another tool:

    id            deterministic hash of (website key, CRM account id,
                  kind, proposed value) - deliberately NOT of the
                  run or snapshot, so the same proposal always gets
                  the same id and a re-run recognises it as already
                  decided
    kind          create / update_fields / reparent / chow /
                  mark_duplicate / inactivate
    location      the website record (with source_url as evidence)
    account       the CRM account as it currently stands (or None)
    changes       field-by-field {field: [old, new]}
    create_fields for create / chow proposals, the new account's fields
    evidence      structured dict: the website values, the CRM
                  values, the per-field comparison outcomes, and the
                  revenue / AR figures when a rule fired
    rule_notes    which brief rule shaped the change (CHOW, duplicate)

Queue order is risk first, then uncertainty: ownership changes
(re-parent / CHOW) before creates and inactivations, those before
duplicate markings, field fixes last; within a risk band, matches
the matcher was less sure about come first.

Proposals are written to data/proposals.json by the pipeline and
read by the review app. Nothing in this module writes to the CRM.
"""

from __future__ import annotations

import hashlib
import json

from . import rules

_RISK = {"chow": 0, "reparent": 0, "create": 1, "inactivate": 1,
         "mark_duplicate": 2, "update_fields": 3}


def proposal_id(website_key: str | None, crm_id: str | None,
                kind: str, proposed_value) -> str:
    """Deterministic id for one proposed change.

    Hashes the proposal's content - what should change, on which
    account, to what value - so the same change proposed by any run
    gets the same id, and a changed proposal gets a new one.
    """
    payload = json.dumps([website_key, crm_id, kind, proposed_value],
                         sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _evidence(entry: dict) -> dict:
    loc, acct = entry.get("location"), entry.get("account")
    ev = {"comparison": entry.get("comparison")}
    if loc:
        ev["website"] = {
            "name": loc["name"], "street": loc["street"],
            "city": loc["city"], "state": loc["state"],
            "zip": loc["zip"], "source_url": loc["source_url"],
        }
    if acct:
        ev["crm"] = {
            "id": acct["id"], "name": acct["raw"].get("name"),
            "street": acct["raw"].get("street"),
            "city": acct["raw"].get("city"),
            "state": acct["raw"].get("state"),
            "zip": acct["raw"].get("zip"),
            "parent_id": acct["parent_id"], "status": acct["status"],
            "lifetime_revenue": acct["lifetime_revenue"],
            "outstanding_ar": acct["outstanding_ar"],
        }
    return ev


def _base(entry: dict, kind: str) -> dict:
    loc, acct = entry.get("location"), entry.get("account")
    return {
        "kind": kind,
        "location_slug": loc["slug"] if loc else None,
        "location": loc,
        "account_id": acct["id"] if acct else None,
        "account": acct["raw"] if acct else None,
        "band": entry.get("band"),
        "evidence": _evidence(entry),
        "rule_notes": [],
        "changes": {},
        "create_fields": None,
    }


def build_proposals(classified: list[dict]) -> list[dict]:
    """Build the ordered proposal list from matcher classifications."""
    proposals: list[dict] = []

    for entry in classified:
        cls = entry["class"]
        loc, acct = entry.get("location"), entry.get("account")
        parent_id = entry["parent_id"]

        if cls == "matched_clean":
            continue

        if cls == "matched_fix":
            if entry["field_changes"]:
                p = _base(entry, "update_fields")
                p["changes"] = entry["field_changes"]
                p["id"] = proposal_id(
                    loc["slug"], acct["id"], "update_fields",
                    entry["field_changes"])
                proposals.append(p)
            plan = entry["parent_plan"]
            if plan and plan["action"] == "patch_parent":
                p = _base(entry, "reparent")
                p["changes"] = {
                    "parent_id": [acct["parent_id"], parent_id]}
                p["rule_notes"] = [plan["reason"]]
                p["id"] = proposal_id(
                    loc["slug"], acct["id"], "reparent", parent_id)
                proposals.append(p)
            elif plan and plan["action"] == "chow":
                p = _base(entry, "chow")
                p["changes"] = {
                    "parent_id": [acct["parent_id"], parent_id]}
                p["create_fields"] = plan["create"]
                p["rule_notes"] = [plan["reason"]]
                p["id"] = proposal_id(
                    loc["slug"], acct["id"], "chow", plan["create"])
                proposals.append(p)

        elif cls == "location_only":
            p = _base(entry, "create")
            p["create_fields"] = {
                "name": loc["name"], "street": loc["street"],
                "city": loc["city"], "state": loc["state"],
                "zip": loc["zip"], "parent_id": parent_id,
                "status": "Active",
                "note": ("Created by CRM cleanup: this community is "
                         "listed on the Bellhaven website "
                         f"({loc['source_url']}) but had no CRM "
                         "account."),
                "lifetime_revenue": 0, "outstanding_ar": 0,
                "duplicate_of_account": None,
                "chow_current_account": None,
            }
            p["id"] = proposal_id(
                loc["slug"], None, "create", p["create_fields"])
            proposals.append(p)

        elif cls == "crm_only":
            p = _base(entry, "inactivate")
            note = ("Inactivated by CRM cleanup: this account is "
                    "under the Bellhaven parent but the facility is "
                    "not listed on the Bellhaven website.")
            p["changes"] = {
                "status": [acct["status"], "Inactive"],
                "note": [acct["raw"].get("note"), note],
            }
            p["id"] = proposal_id(
                None, acct["id"], "inactivate", "Inactive")
            proposals.append(p)

        elif cls == "duplicate":
            survivor = entry["survivor"]
            plan = rules.plan_duplicate(survivor["raw"], acct["raw"])
            p = _base(entry, "mark_duplicate")
            p["changes"] = {
                field: [acct["raw"].get(field), value]
                for field, value in plan["patch"].items()}
            p["survivor_id"] = survivor["id"]
            p["rule_notes"] = [plan["reason"]]
            p["id"] = proposal_id(
                None, acct["id"], "mark_duplicate", survivor["id"])
            proposals.append(p)

    proposals.sort(key=lambda p: (
        _RISK[p["kind"]],
        0 if p["band"] == "possible" else 1,
        p["id"]))
    return proposals
