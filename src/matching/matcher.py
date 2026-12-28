"""Match website locations to CRM accounts and classify each one.

Inputs : prepared locations and prepared accounts (the output of
         src/matching/prepare.py - raw records go through preparation
         first, so this module only ever sees structured fields)
Output : one classification per location and per Bellhaven-parent
         CRM account (proposals.py turns them into proposals):

    matched_clean     - a CRM account matches and needs no change
    matched_fix       - a CRM account matches but something is wrong
                        (wrong parent, outdated name, stale fields)
    location_only     - on the website, no CRM account yet -> create
    crm_only          - a CRM account under the Bellhaven parent that
                        is no longer on the website -> inactivate
    duplicate         - a second CRM account for a facility that
                        already has one -> mark as duplicate

Every location is compared against EVERY CRM account. parent_id is
never used to narrow the search: a wrong parent_id is one of the
things being fixed, so it cannot also be the filter. Instead the
parent is evidence, read after a match is found:

    matched + parent correct  -> clean (or a field fix)
    matched + parent wrong    -> a re-parent / CHOW proposal
    parent correct + no match -> a possible inactivation

Comparison is field by field - name, street, city, state, ZIP - and
each field lands in one of three outcomes: match, close, or miss.
The per-field outcomes ARE the evidence; they are attached to every
classification and shown to the reviewer. A simple additive score
over the outcomes is used for exactly one thing: ordering candidate
pairs for the greedy assignment. It decides nothing on its own. (The
three outcomes are the link / possible-link / non-link bands of
Fellegi & Sunter 1969, implemented as a checklist instead of
arithmetic - see ARCHITECTURE.md.)

A pair is a candidate when the address and name evidence agree
strongly: street and ZIP both line up, or the name lines up and the
street nearly does. Assignment is then greedy 1-to-1: pairs are
taken best-first, each location gets one account and each account
serves one location. There is deliberately NO clustering /
transitive closure (it chains unrelated records together and cannot
be explained in one sentence). The one grouping is duplicate
detection INSIDE the CRM - accounts sharing a name, a street, a
ZIP and a parent - which
outputs duplicate-marking proposals, never merges.

Ties between equally good candidates are broken by the account's
business standing, never by account id: the current account of a
completed CHOW first, then Active accounts, then Inactive ones.
Accounts that are already history - marked as a duplicate, or the
preserved old account of a completed CHOW - do not compete at all.

A location name does not always start with "Bellhaven" (e.g.
"Amberly Manor", "The Arbors at Bellhaven - Dayton"), so name
matching never assumes the prefix.

At this scale (34 x ~120 = 4,080 pairs) every pair is compared, so
pair completeness is 1.0 by construction and no blocking/indexing
stage exists.
"""

from __future__ import annotations


from . import rules
from .normalize import edit_distance, name_key, street_key

_FIELDS = ("name", "street", "city", "state", "zip")

# Points per field outcome. Used ONLY to order candidate pairs for
# the greedy assignment; the outcomes themselves are the evidence.
_POINTS = {
    "name": {"match": 3.0, "close": 1.5, "miss": 0.0},
    "street": {"match": 3.0, "close": 1.5, "miss": 0.0},
    "city": {"match": 1.0, "close": 0.5, "miss": 0.0},
    "state": {"match": 1.0, "close": 0.0, "miss": 0.0},
    "zip": {"match": 2.0, "close": 0.5, "miss": 0.0},
}


# This cleanup serves one client, and the brief names it: Bellhaven.
# Its HQ account is a known record, not something to discover by
# searching names - the id is a constant. (Test fixtures and the
# mock CRM use the same constant, so every dataset agrees on it.)
PARENT_ACCOUNT_ID = "0015QAPLGS3FVYEEEM"


def find_parent_id(accounts: list[dict]) -> str | None:
    """Return the Bellhaven parent account id.

    Hardcoded on purpose: the parent every Bellhaven facility should
    hang under is PARENT_ACCOUNT_ID. If that account is absent from
    the snapshot the dataset is not the Bellhaven CRM this tool was
    built for, and matching must not guess a substitute.
    """
    if any(a["id"] == PARENT_ACCOUNT_ID for a in accounts):
        return PARENT_ACCOUNT_ID
    return None


def _tokens(key: str | None) -> set[str]:
    return set((key or "").split())


def _name_outcome(loc: dict, acct: dict) -> str:
    if loc["name_key"] and loc["name_key"] == acct["name_key"]:
        return "match"
    a, b = _tokens(loc["name_key"]), _tokens(acct["name_key"])
    if a and b and len(a & b) / len(a | b) >= 0.5:
        return "close"
    return "miss"


def _street_outcome(loc: dict, acct: dict) -> str:
    lk, ak = street_key(loc["street"]), street_key(acct["street"])
    if lk and lk == ak:
        return "match"
    # Same street name, different house number (or vice versa).
    lt, at = (lk or "").split(), (ak or "").split()
    if lt and at and lt[1:] == at[1:] and lt[1:]:
        return "close"
    return "miss"


def _city_outcome(loc: dict, acct: dict) -> str:
    a, b = name_key(loc["city"] or ""), name_key(acct["city"] or "")
    if a and a == b:
        return "match"
    # Short field, typo-prone: within two edits (a swapped pair of
    # letters counts as one) the names are the same city, mistyped.
    if a and b and edit_distance(a, b) <= 2:
        return "close"
    return "miss"


def compare_fields(loc: dict, acct: dict) -> dict:
    """Compare one location against one account, field by field.

    Returns {field: "match"|"close"|"miss"} plus a "score" used only
    to order candidates for the greedy assignment.
    """
    outcomes = {
        "name": _name_outcome(loc, acct),
        "street": _street_outcome(loc, acct),
        "city": _city_outcome(loc, acct),
        "state": "match" if loc["state"] and loc["state"] == acct["state"]
                 else "miss",
        "zip": "match" if loc["zip"] and loc["zip"] == acct["zip"]
               else ("close" if loc["zip"] and acct["zip"]
                     and loc["zip"][:3] == acct["zip"][:3] else "miss"),
    }
    outcomes["score"] = sum(_POINTS[f][outcomes[f]] for f in _FIELDS)
    return outcomes


def _is_candidate(cmp: dict) -> bool:
    return (
        (cmp["street"] == "match" and cmp["zip"] in ("match", "close"))
        or (cmp["name"] == "match" and cmp["street"] in ("match", "close"))
        or (cmp["name"] == "close" and cmp["street"] == "match"
            and cmp["city"] == "match")
    )


def _band(cmp: dict) -> str:
    """clear = every field agrees; possible = a candidate with doubts."""
    if all(cmp[f] == "match" for f in _FIELDS):
        return "clear"
    return "possible"


def _field_changes(loc: dict, acct: dict, cmp: dict) -> dict:
    """Website values for every field that did not compare 'match'.

    A field that compares equal under the compare-time keys (e.g.
    'Lane' vs 'Ln') is left alone - the difference is cosmetic and
    not worth a reviewer's time. Anything else takes the website
    value, because the website is the source of truth.
    """
    changes = {}
    for f in _FIELDS:
        if cmp[f] != "match" and loc[f] != acct.get(f):
            changes[f] = [acct.get(f), loc[f]]
    return changes


def match(locations: list[dict], accounts: list[dict]) -> list[dict]:
    """Return the classification for every location and CRM account.

    `locations` and `accounts` are PREPARED records (see prepare.py).
    """
    parent_id = find_parent_id(accounts)
    if parent_id is None:
        # Without the Bellhaven parent there is no standard to judge
        # parent correctness against and no destination to propose;
        # continuing would generate parent_id -> None proposals.
        raise ValueError(
            "Bellhaven parent account %s is not in the snapshot; "
            "aborting instead of proposing against a missing parent"
            % PARENT_ACCOUNT_ID)
    by_id = {a["id"]: a for a in accounts}

    # Accounts that are history, not current records, never compete
    # for a website location: an account already marked as a
    # duplicate (duplicate_of_account set) and an account whose CHOW
    # already completed (chow_current_account set) are preserved
    # exactly as they are. Letting one compete could reactivate a
    # known duplicate or re-run a completed CHOW.
    def _is_history(a: dict) -> bool:
        return bool(a.get("duplicate_of_account")
                    or a.get("chow_current_account"))

    # The account a completed CHOW points at is the facility's
    # current account: it wins ties over every other candidate.
    chow_targets = {a["chow_current_account"] for a in accounts
                    if a.get("chow_current_account")}

    def _rank(a: dict) -> int:
        if a["id"] in chow_targets:
            return 0            # current CHOW account
        return 1 if a.get("status") == "Active" else 2

    # 1. Compare every pair; keep the candidates.
    pairs = []
    for loc in locations:
        for acct in accounts:
            if acct["id"] == parent_id or _is_history(acct):
                continue
            cmp = compare_fields(loc, acct)
            if _is_candidate(cmp):
                pairs.append((cmp["score"], _rank(acct), loc["slug"],
                              acct["id"], cmp))

    # 2. Greedy 1-to-1 assignment, best pairs first. Score orders
    #    the evidence; on a tie the account's business standing
    #    decides (CHOW current account, then Active, then Inactive),
    #    never the raw account id.
    pairs.sort(key=lambda p: (-p[0], p[1], p[2], p[3]))
    assigned_loc: dict[str, tuple[dict, dict]] = {}
    assigned_acct: set[str] = set()
    for _score, _rk, slug, acct_id, cmp in pairs:
        if slug in assigned_loc or acct_id in assigned_acct:
            continue
        assigned_loc[slug] = (by_id[acct_id], cmp)
        assigned_acct.add(acct_id)

    # 3. Duplicate groups inside the CRM: same street + ZIP +
    #    parent, and the same facility name. The parent is part of
    #    the key on purpose: two accounts that agree on everything
    #    EXCEPT the parent are not duplicates - they are the residue
    #    of a parent move (a facility that was re-parented, or a CHOW
    #    pair whose old account must be preserved), and marking one
    #    as a duplicate would be wrong. The name check is there for
    #    the mirror reason: two DIFFERENT facilities can share one
    #    address (a campus with two communities under one parent),
    #    and an address alone must not mark one of them a duplicate.
    #    Names count as the same when one is the other plus a
    #    trailing marker ("Bellhaven of Maplewood (old record)").
    def _same_name(a: dict, b: dict) -> bool:
        ka, kb = a.get("name_key"), b.get("name_key")
        if not ka or not kb:
            return False
        return ka == kb or ka.startswith(kb + " ") \
            or kb.startswith(ka + " ")

    groups: dict[tuple, list[dict]] = {}
    for acct in accounts:
        if acct["id"] == parent_id or not acct.get("parent_id") \
                or _is_history(acct):
            continue
        key = (street_key(acct["street"]), acct["zip"],
               acct.get("parent_id"))
        if key[0] and key[1]:
            groups.setdefault(key, []).append(acct)
    loser_of: dict[str, dict] = {}   # loser id -> survivor account
    survivor_ids: set[str] = set()   # accounts that won a cluster
    review_ids: set[str] = set()     # duplicate conflicts: human call
    for group in groups.values():
        if len(group) < 2:
            continue
        if not any(a["parent_id"] == parent_id for a in group):
            continue
        # Split the address group into same-name clusters; only a
        # cluster of 2+ holds duplicates of one facility.
        clusters: list[list[dict]] = []
        for acct in group:
            for cluster in clusters:
                if _same_name(cluster[0], acct):
                    cluster.append(acct)
                    break
            else:
                clusters.append([acct])
        for cluster in clusters:
            if len(cluster) < 2:
                continue
            # Billing decides survival before the website match does:
            # an account carrying revenue AND outstanding AR holds
            # financial history that must not be stranded on an
            # inactivated record. Exactly one such account survives,
            # even if the website matched the other copy. Two or
            # more is a genuine conflict - flag the whole cluster
            # for manual review and propose nothing for any of them.
            billing = [a for a in cluster if rules.needs_chow(a)]
            if len(billing) >= 2:
                review_ids.update(a["id"] for a in cluster)
                continue
            survivor = billing[0] if billing else _pick_survivor(
                cluster, assigned_acct)
            survivor_ids.add(survivor["id"])
            for acct in cluster:
                if acct["id"] != survivor["id"]:
                    loser_of[acct["id"]] = survivor

    loser_by_survivor = {s["id"]: lid for lid, s in loser_of.items()}
    loc_of_acct: dict[str, dict] = {}
    for _loc in locations:
        _got = assigned_loc.get(_loc["slug"])
        if _got is not None:
            loc_of_acct[_got[0]["id"]] = _loc

    # 4. Classify.
    classified: list[dict] = []
    for loc in locations:
        got = assigned_loc.get(loc["slug"])
        if got is None:
            classified.append({
                "class": "location_only", "location": loc,
                "account": None, "comparison": None, "band": None,
                "parent_id": parent_id})
            continue
        acct, cmp = got
        if acct["id"] in loser_of:
            # The website matched this copy, but the duplicate
            # survivor is the other copy (it carries the billing
            # history). The facility is covered by the survivor;
            # this copy is proposed as the duplicate.
            classified.append({
                "class": "duplicate", "location": loc, "account": acct,
                "comparison": cmp, "band": _band(cmp),
                "parent_id": parent_id,
                "survivor": loser_of[acct["id"]],
                "fix_entry": {
                    "location": loc, "account": acct, "comparison": cmp,
                    "field_changes": _field_changes(loc, acct, cmp),
                    "parent_plan": (
                        rules.plan_reparent(acct, parent_id, loc)
                        if acct["parent_id"] != parent_id else None)}})
            continue
        if acct["id"] in review_ids:
            # The matched account sits in a duplicate cluster whose
            # survivor cannot be decided automatically (two copies
            # carry billing history). Freeze it: no field, parent or
            # contact proposals until a human decides.
            classified.append({
                "class": "needs_review", "location": loc,
                "account": acct, "comparison": cmp,
                "band": _band(cmp), "parent_id": parent_id})
            continue
        entry = {
            "location": loc, "account": acct, "comparison": cmp,
            "band": _band(cmp), "parent_id": parent_id,
            "field_changes": _field_changes(loc, acct, cmp),
            "parent_plan": None,
        }
        if acct["parent_id"] != parent_id:
            entry["parent_plan"] = rules.plan_reparent(
                acct, parent_id, loc)
        entry["class"] = "matched_fix" if (
            entry["field_changes"] or entry["parent_plan"]) \
            else "matched_clean"
        if acct["id"] in loser_by_survivor:
            # This account survives a duplicate pair. Its own fixes
            # belong on the duplicate page, under this copy, shown
            # if the reviewer selects it - not in a separate store.
            entry["dup_partner"] = loser_by_survivor[acct["id"]]
        classified.append(entry)

    for acct in accounts:
        if acct["id"] == parent_id or acct["id"] in assigned_acct:
            continue
        if _is_history(acct):
            continue            # preserved history: no new proposals
        if acct["id"] in review_ids:
            classified.append({
                "class": "needs_review", "location": None,
                "account": acct, "comparison": None, "band": None,
                "parent_id": parent_id})
            continue
        if acct["id"] in survivor_ids:
            continue            # the surviving copy: it IS the
                                # facility's account, never a
                                # not-on-website candidate
        if acct["id"] in loser_of:
            surv = loser_of[acct["id"]]
            loc = loc_of_acct.get(surv["id"])
            entry = {
                "class": "duplicate", "location": loc, "account": acct,
                "comparison": None, "band": None, "parent_id": parent_id,
                "survivor": surv}
            if loc is not None:
                # Duplicate is the one classification that overlaps
                # another: if the reviewer keeps THIS copy instead,
                # it needs the same fixes any matched account would
                # get. Compute them now, against the website record
                # the survivor matched, so the review page can show
                # them under this copy if it is chosen.
                cmp2 = compare_fields(loc, acct)
                entry["fix_entry"] = {
                    "location": loc, "account": acct, "comparison": cmp2,
                    "field_changes": _field_changes(loc, acct, cmp2),
                    "parent_plan": (
                        rules.plan_reparent(acct, parent_id, loc)
                        if acct["parent_id"] != parent_id else None)}
            classified.append(entry)
            continue
        if acct["parent_id"] != parent_id:
            continue            # another operator's account: not ours
        if acct.get("status") == "Inactive" \
                or acct.get("duplicate_of_account"):
            continue            # already dealt with in the CRM
        classified.append({
            "class": "crm_only", "location": None, "account": acct,
            "comparison": None, "band": None, "parent_id": parent_id})

    return classified


def _pick_survivor(group: list[dict], assigned_acct: set[str]) -> dict:
    """Fallback survivor choice for a duplicated facility.

    The caller decides the billing-critical cases first (an account
    with revenue AND outstanding AR survives over the website match;
    two such accounts go to manual review instead). Here, the copy
    the matcher assigned to the website location wins - it is the
    one whose fields agree with the source of truth. Failing that,
    the copy carrying any billing history (revenue or AR) wins,
    because that history must not be stranded on an inactivated
    account. Failing both, the lowest id - a deterministic tie-break.
    """
    assigned = [a for a in group if a["id"] in assigned_acct]
    if assigned:
        return assigned[0]
    with_history = [a for a in group
                    if a.get("lifetime_revenue") or a.get("outstanding_ar")]
    return min(with_history or group, key=lambda a: str(a["id"]))
