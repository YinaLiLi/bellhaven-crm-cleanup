"""Turn classifications into reviewable change proposals.

A proposal is the unit the human reviewer approves or rejects. It is
built from three separate parts, because they answer three different
questions:

    match     WHAT was paired: the website location, the CRM account
              it was paired with, and the per-field comparison - the
              evidence the pairing rests on.
    problem   WHAT is wrong: exactly one of the four problems, taken
              from the brief's own classification (the fifth
              possibility it names, a confident match, has no problem
              and produces no proposal):
                  needs_fix       a matched account that needs a fix
                                  - stale fields or a wrong parent;
                                  WHICH fix is not stated here, it is
                                  exactly what the actions say. A
                                  facility needing BOTH gets two
                                  proposals, so the reviewer can
                                  approve one and reject the other
                  missing_in_crm  a website location with no CRM
                                  account yet
                  not_on_website  a Bellhaven-parent account that no
                                  longer appears on the website
                  duplicate       a second account for a facility that
                                  already has one, under the SAME
                                  parent (same address under a
                                  different parent is a parent move,
                                  not a duplicate)
                  needs_review    a duplicate cluster whose survivor
                                  cannot be decided automatically
                                  (two copies both carry revenue and
                                  outstanding AR); the proposal has
                                  no actions and exists only to flag
                                  the conflict for a human
    actions   WHAT to do about it: an ordered list of the only two
              operations the CRM supports -
                  {"op": "create", "fields": {...}}
                  {"op": "update", "account_id": ..., "set":
                      {field: [old, new], ...}}
              There is no delete: inactivating and duplicate-marking
              are updates of the status / duplicate_of_account fields.
              Order matters: a CHOW proposal is create-then-update,
              because the update writes the new account's id into the
              old account's chow_current_account - written in the
              proposal as the placeholder "$created" and resolved by
              the review app at apply time.

Plus two bookkeeping fields:

    id          deterministic hash of (website key, CRM account id,
                problem, actions) - deliberately NOT of the run or
                snapshot, so the same proposal always gets the same
                id and a re-run recognises it as already decided
    rule_notes  which brief rule shaped the change (CHOW, duplicate)

Queue order is risk first, then uncertainty: parent problems before
creates and inactivations, those before duplicates, field fixes
last; within a risk band, matches the matcher was less sure about
come first.

Proposals are written to data/proposals.json by the pipeline and
read by the review app. Nothing in this module writes to the CRM.
"""

from __future__ import annotations

import hashlib
import json

from . import rules

_RISK = {"needs_fix": 0, "needs_review": 0, "missing_in_crm": 1,
         "not_on_website": 1, "duplicate": 2}

CREATED_REF = "$created"


def proposal_id(website_key: str | None, crm_id: str | None,
                problem: str, actions: list[dict]) -> str:
    """Deterministic id for one proposal.

    Hashes the proposal's content - what problem, on which pairing,
    solved by which actions - so the same proposal from any run gets
    the same id, and a changed proposal gets a new one.
    """
    payload = json.dumps([website_key, crm_id, problem, actions],
                         sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _match(entry: dict) -> dict:
    loc, acct = entry.get("location"), entry.get("account")
    match = {
        "location": loc,
        "account_id": acct["id"] if acct else None,
        "account": None,
        "comparison": entry.get("comparison"),
        "band": entry.get("band"),
        "survivor_id": (entry["survivor"]["id"]
                        if entry.get("survivor") else None),
    }
    if acct:
        match["account"] = {
            "id": acct["id"], "name": acct["name"],
            "street": acct["street"], "city": acct["city"],
            "state": acct["state"], "zip": acct["zip"],
            "parent_id": acct["parent_id"], "status": acct["status"],
            "lifetime_revenue": acct["lifetime_revenue"],
            "outstanding_ar": acct["outstanding_ar"],
        }
    return match


def _update(account_id: str, changes: dict) -> dict:
    return {"op": "update", "account_id": account_id, "set": changes}


def _create(fields: dict) -> dict:
    return {"op": "create", "fields": fields}


def _subrisk(p: dict) -> int:
    """Within needs_fix: parent changes, field fixes, contact fixes."""
    if p["problem"] != "needs_fix":
        return 0
    for a in p["actions"]:
        if a["op"] in ("create_contact", "update_contact"):
            return 2
        if a["op"] == "create" or "parent_id" in a.get("set", {}):
            return 0
    return 1


def _contact_proposals(entry: dict, contacts_by_account: dict) -> list[dict]:
    """Proposals reconciling one matched store's Administrator contact.

    The website names one administrator per community. The CRM side
    of that fact is the account's active contact whose title is
    "Administrator" - other titles (Director of Nursing, Billing
    Coordinator, ...) are different roles and are not compared.
    Three outcomes:

    - an Administrator contact carries the website's name: no
      proposal, the two sources agree;
    - an Administrator contact exists under a different name, and
      the website's name appears under no title on the account: the
      CRM contact is a different PERSON, not a misspelling - a
      contact record is never renamed. One needs_fix proposal
      inactivates the old contact and creates a new one for the
      website's administrator;
    - no Administrator contact at all: one needs_fix proposal
      creating it, with the name from the website (the website
      publishes no email or direct phone for the person, so those
      stay empty rather than being filled with the facility's).
    """
    loc, acct = entry.get("location"), entry.get("account")
    admin = (loc.get("administrator") or "").strip()
    if not admin:
        return []
    contacts = [c for c in contacts_by_account.get(acct["id"], [])
                if c.get("is_active", True)]
    admins = [c for c in contacts
              if (c.get("title") or "").strip().lower() == "administrator"]
    if any((c.get("name") or "").strip().lower() == admin.lower()
           for c in contacts):
        return []
    match = _match(entry)
    create_new = {"op": "create_contact", "fields": {
        "account_id": acct["id"], "name": admin,
        "title": "Administrator", "email": "", "phone": "",
        "is_active": True}}
    if admins:
        contact = sorted(admins, key=lambda c: str(c.get("contact_id")))[0]
        match["contact"] = {
            "id": contact.get("contact_id"), "name": contact.get("name"),
            "title": contact.get("title")}
        actions = [
            {"op": "update_contact",
             "contact_id": contact.get("contact_id"),
             "set": {"is_active": [True, False]}},
            create_new]
        notes = ["The website names a different administrator than "
                 "the CRM contact with the Administrator title, and "
                 "the website name appears under no title on this "
                 "account: a different person, not a misspelling. "
                 "The old contact is inactivated (never renamed) "
                 "and a new contact is created."]
    else:
        match["contact"] = None
        actions = [create_new]
        notes = ["The website names an administrator for this "
                 "community; the CRM account has no contact with "
                 "the Administrator title."]
    p = {"problem": "needs_fix", "match": match, "actions": actions,
         "rule_notes": notes}
    p["id"] = proposal_id(loc["slug"], acct["id"], "needs_fix", actions)
    return [p]


def build_proposals(classified: list[dict],
                    contacts: list[dict] | None = None) -> list[dict]:
    """Build the ordered proposal list from matcher classifications.

    When the CRM contacts snapshot is supplied, matched stores also
    get their Administrator contact reconciled (see
    _contact_proposals); without it, account proposals only.
    """
    proposals: list[dict] = []
    contacts_by_account: dict[str, list[dict]] = {}
    for c in contacts or []:
        contacts_by_account.setdefault(c.get("account_id"), []).append(c)

    def emit(entry, problem, actions, notes):
        loc, acct = entry.get("location"), entry.get("account")
        p = {
            "problem": problem,
            "match": _match(entry),
            "actions": actions,
            "rule_notes": notes,
        }
        p["id"] = proposal_id(
            loc["slug"] if loc else None,
            acct["id"] if acct else None, problem, actions)
        proposals.append(p)

    def emit_tagged(entry, problem, actions, notes, link, for_acct):
        """emit() plus the routing markers the review model uses to
        place the proposal on a duplicate page, under the copy it
        would fix if that copy is the one kept."""
        loc, acct = entry.get("location"), entry.get("account")
        p = {
            "problem": problem,
            "match": _match(entry),
            "actions": actions,
            "rule_notes": notes,
            "dup_link": link,
            "for_account": for_acct,
        }
        p["id"] = proposal_id(
            loc["slug"] if loc else None,
            acct["id"] if acct else None, problem, actions)
        proposals.append(p)

    for entry in classified:
        cls = entry["class"]
        loc, acct = entry.get("location"), entry.get("account")
        parent_id = entry["parent_id"]

        if cls == "matched_clean":
            continue

        if cls == "matched_fix":
            # Field fixes and parent fixes are separate proposals:
            # the reviewer decides each on its own. Exception: a
            # CHOW account is preserved exactly as-is for billing,
            # so its field corrections are NOT proposed against the
            # old record - the replacement account is created with
            # the website's current values instead.
            plan0 = entry["parent_plan"]
            if entry["field_changes"] and not (
                    plan0 and plan0["action"] == "chow"):
                emit(entry, "needs_fix",
                     [_update(acct["id"], entry["field_changes"])], [])
            plan = entry["parent_plan"]
            if plan and plan["action"] == "patch_parent":
                emit(entry, "needs_fix",
                     [_update(acct["id"], {
                         "parent_id": [acct["parent_id"], parent_id]})],
                     [plan["reason"]])
            elif plan and plan["action"] == "chow":
                emit(entry, "needs_fix",
                     [_create(plan["create"]),
                      _update(acct["id"], {
                          "chow_current_account": [
                              acct.get("chow_current_account"),
                              CREATED_REF]})],
                     [plan["reason"]])

        elif cls == "location_only":
            emit(entry, "missing_in_crm",
                 [_create({
                     "name": loc["name"], "street": loc["street"],
                     "city": loc["city"], "state": loc["state"],
                     "zip": loc["zip"], "parent_id": parent_id,
                     "phone": loc.get("phone") or "",
                     "care_type": (loc.get("care_offerings") or [""])[0],
                     "status": "Active",
                     "note": ("Created by Admin 01: on the website, "
                              "no CRM account existed."),
                     "lifetime_revenue": 0, "outstanding_ar": 0,
                     "duplicate_of_account": None,
                     "chow_current_account": None,
                 })], [])

        elif cls == "crm_only":
            note = "Inactivated by Admin 01: not on the Bellhaven website."
            emit(entry, "not_on_website",
                 [_update(acct["id"], {
                     "status": [acct["status"], "Inactive"],
                     "note": [acct["raw"].get("note"), note],
                 })], [])

        elif cls == "duplicate":
            survivor = entry["survivor"]
            plan = rules.plan_duplicate(
                {"id": survivor["id"], "name": survivor["name"]},
                {"id": acct["id"], "name": acct["name"]})
            # Location stripped for the duplicate proposal itself:
            # its id predates fix_entry and must not change.
            emit({**entry, "location": None}, "duplicate",
                 [_update(acct["id"], {
                     field: [acct["raw"].get(field), value]
                     for field, value in plan["patch"].items()})],
                 [plan["reason"]])
            # The fixes THIS copy would need if it were kept
            # instead. They ride along tagged for the duplicate
            # page, where they appear under this copy only after
            # the reviewer selects it.
            fix = entry.get("fix_entry")
            if fix is not None:
                link = "dup-" + acct["id"]
                if fix["field_changes"]:
                    emit_tagged(fix, "needs_fix",
                                [_update(acct["id"],
                                         fix["field_changes"])],
                                [], link, acct["id"])
                fplan = fix["parent_plan"]
                if fplan and fplan["action"] == "patch_parent":
                    emit_tagged(fix, "needs_fix",
                                [_update(acct["id"], {
                                    "parent_id": [acct["parent_id"],
                                                  parent_id]})],
                                [fplan["reason"]], link, acct["id"])
                web_phone = (fix["location"].get("phone") or "").strip()
                crm_phone = acct["raw"].get("phone") or ""
                if web_phone and crm_phone and web_phone != crm_phone:
                    emit_tagged(fix, "needs_fix",
                                [_update(acct["id"], {
                                    "phone": [crm_phone, web_phone]})],
                                ["The account phone differs from the "
                                 "phone the website publishes for "
                                 "this community."], link, acct["id"])
                if contacts is not None:
                    for p in _contact_proposals(fix,
                                                contacts_by_account):
                        p["dup_link"] = link
                        p["for_account"] = acct["id"]
                        proposals.append(p)

        elif cls == "needs_review":
            # A duplicate cluster whose survivor cannot be decided
            # automatically: two copies both carry revenue and
            # outstanding AR. The proposal carries NO actions - it
            # exists so the conflict is visible in the review queue
            # and a human decides. Approving or rejecting it writes
            # nothing; the decision is simply recorded.
            emit(entry, "needs_review", [],
                 ["Two CRM accounts for this facility both carry "
                  "revenue and outstanding AR, so neither may be "
                  "inactivated automatically. Flagged for manual "
                  "review; no change is proposed."])

    if contacts is not None:
        for entry in classified:
            if entry["class"] not in ("matched_clean", "matched_fix"):
                continue
            plan = entry.get("parent_plan")
            if plan and plan["action"] == "chow":
                # The old account is preserved exactly as-is, so its
                # contacts are never touched. The NEW account starts
                # with no contacts: the website's administrator is
                # created on it, as an extra action of the CHOW
                # proposal itself (account_id "$created", resolved
                # when the proposal is applied).
                admin = (entry["location"].get("administrator")
                         or "").strip()
                if admin:
                    for p in proposals:
                        if p["match"].get("account_id") == \
                                entry["account"]["id"] and any(
                                a["op"] == "create"
                                for a in p["actions"]):
                            p["actions"].append({
                                "op": "create_contact", "fields": {
                                    "account_id": "$created",
                                    "name": admin,
                                    "title": "Administrator",
                                    "email": "", "phone": "",
                                    "is_active": True}})
                            p["rule_notes"] = list(
                                p.get("rule_notes") or []) + [
                                "The website's administrator is "
                                "created as a contact on the NEW "
                                "account; the old account's contacts "
                                "are left exactly as they are."]
                            p["id"] = proposal_id(
                                entry["location"]["slug"],
                                entry["account"]["id"],
                                p["problem"], p["actions"])
                            break
                continue
            proposals.extend(
                _contact_proposals(entry, contacts_by_account))

    # The account's phone is the community's published contact
    # number; the website is the source for it. A difference is its
    # own needs_fix proposal (separate from the field fixes, so the
    # reviewer decides it on its own), built from the raw account
    # because the matcher itself does not compare phone.
    for entry in classified:
        if entry["class"] not in ("matched_clean", "matched_fix"):
            continue
        plan = entry.get("parent_plan")
        if plan and plan["action"] == "chow":
            continue  # old account stays untouched; see the CHOW create
        loc, acct = entry["location"], entry["account"]
        web_phone = (loc.get("phone") or "").strip()
        crm_phone = acct["raw"].get("phone") or ""
        if web_phone and crm_phone and web_phone != crm_phone:
            actions = [_update(acct["id"],
                               {"phone": [crm_phone, web_phone]})]
            p = {"problem": "needs_fix", "match": _match(entry),
                 "actions": actions,
                 "rule_notes": ["The account phone differs from the "
                                "phone the website publishes for "
                                "this community."]}
            p["id"] = proposal_id(loc["slug"], acct["id"],
                                  "needs_fix", actions)
            proposals.append(p)

    # A facility that is on the website but whose CRM account is
    # Inactive is live in the real world and closed only on paper -
    # the account may have been inactivated by an earlier cleanup or
    # a reset. Reactivating it is its own needs_fix proposal, so the
    # reviewer decides it explicitly instead of the match silently
    # sitting on a dead account. (A CHOW old account is exempt: it is
    # preserved exactly as it is.)
    for entry in classified:
        if entry["class"] not in ("matched_clean", "matched_fix"):
            continue
        plan = entry.get("parent_plan")
        if plan and plan["action"] == "chow":
            continue
        loc, acct = entry["location"], entry["account"]
        if acct.get("status") == "Inactive":
            actions = [_update(acct["id"],
                               {"status": ["Inactive", "Active"]})]
            p = {"problem": "needs_fix", "match": _match(entry),
                 "actions": actions,
                 "rule_notes": ["This facility is on the website, "
                                "but its CRM account is Inactive; "
                                "the proposal sets it back to "
                                "Active."]}
            p["id"] = proposal_id(loc["slug"], acct["id"],
                                  "needs_fix", actions)
            proposals.append(p)

    # The surviving copy's own fix proposals belong on the
    # duplicate page too, under the surviving copy: which fixes are
    # live depends on which version the reviewer keeps.
    surv_to_loser = {
        e["account"]["id"]: e["dup_partner"]
        for e in classified if e.get("dup_partner")}
    if surv_to_loser:
        for p in proposals:
            acct_id = p["match"].get("account_id")
            if p["problem"] == "needs_fix" and acct_id in surv_to_loser:
                p["dup_link"] = "dup-" + surv_to_loser[acct_id]
                p["for_account"] = acct_id

    proposals.sort(key=lambda p: (
        _RISK[p["problem"]], _subrisk(p),
        0 if p["match"]["band"] == "possible" else 1,
        p["id"]))
    return proposals
