"""Terminal review app - the same review queue as the web app,
driven from the command line.

Run it with:  python -m src.review.cli
(after:  export BELLHAVEN_CRM_TOKEN=<token from the start page>)

Every undecided item is shown one at a time, grouped by store, with
the website evidence, the current CRM values and the exact change:

    a  approve this one item - written to the CRM through the API
       immediately, then recorded in the decisions log
    A  approve every remaining item for THIS store (each one is
       still applied and recorded individually)
    r  reject this one item - recorded; nothing is written
    s  skip for now - stays undecided, comes back next run
    q  quit - everything already decided stays decided

Approving uses the exact same apply path as the web app
(apply_proposal: read-check-write, drift aborts with nothing
written). Rejecting and clean-match confirmations write nothing.
Decided items are never shown again, so quitting and re-running
picks up where you left off.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ..crm.client import CRMClient, CRMError
from ..scraper import config
from ..state import decisions as decisions_mod
from .app import DriftError, apply_proposal

_PROBLEM_LABEL = {
    "needs_fix": "Match with issues",
    "missing_in_crm": "New site",
    "not_on_website": "Inactive site",
    "duplicate": "Duplicate",
}


def _load_json(path: Path):
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _account_names() -> dict:
    """account id -> name, from the local snapshot (display only)."""
    snap = _load_json(config.DATA_DIR / "crm_accounts.json") or []
    return {a.get("id") or a.get("account_id"): a.get("name")
            for a in snap}


def _fmt_val(field: str, value, names: dict) -> str:
    if value in (None, ""):
        return "(empty)"
    if field == "parent_id" and names.get(value):
        return f"{names[value]} [{value}]"
    if field == "duplicate_of_account" and names.get(value):
        return f"{names[value]} [{value}]"
    if field == "chow_current_account" and value == "$created":
        return "(the new account created by this proposal)"
    return str(value)


def _show_item(store: dict, item: dict, proposal: dict | None,
               names: dict) -> None:
    print()
    print("=" * 72)
    print(f"{store['display_name']}  ({store['city']}, {store['state']})"
          f"  [{store['tag']}]")
    print(f"Item: {item['title']}")
    if proposal is None:
        print("Clean match: the website and the CRM agree for this "
              "store. Approving only records the confirmation; "
              "nothing is written to the CRM.")
        return
    match = proposal.get("match") or {}
    loc = match.get("location") or {}
    acct = match.get("account") or {}
    if loc:
        print(f"  Website: {loc.get('name')} | "
              f"{loc.get('street')}, {loc.get('city')}, "
              f"{loc.get('state')} {loc.get('zip')} | "
              f"{loc.get('phone')} | "
              f"Administrator: {loc.get('administrator')}")
    if acct:
        print(f"  CRM:     {acct.get('name')} | "
              f"{acct.get('street')}, {acct.get('city')}, "
              f"{acct.get('state')} {acct.get('zip')} | "
              f"status {acct.get('status')}")
    print(f"  Problem: {_PROBLEM_LABEL.get(proposal['problem'], proposal['problem'])}")
    for note in proposal.get("rule_notes") or []:
        print(f"  Rule: {note}")
    if item.get("notes"):
        print(f"  Note: {item['notes']}")
    print("  Change:")
    for action in proposal["actions"]:
        op = action["op"]
        if op == "update":
            for field, (old, new) in action["set"].items():
                print(f"    {field}: {_fmt_val(field, old, names)}"
                      f"  ->  {_fmt_val(field, new, names)}")
        elif op == "create":
            f = action["fields"]
            print(f"    CREATE account: {f.get('name')} | "
                  f"{f.get('street')}, {f.get('city')}, "
                  f"{f.get('state')} {f.get('zip')} | "
                  f"{f.get('phone')} | "
                  f"parent {_fmt_val('parent_id', f.get('parent_id'), names)}")
            if f.get("note"):
                print(f"      note: {f['note']}")
        elif op == "create_contact":
            f = action["fields"]
            where = ("the new account created above"
                     if f.get("account_id") == "$created"
                     else "this account")
            print(f"    CREATE contact on {where}: {f.get('name')} "
                  f"({f.get('title')})")
        elif op == "update_contact":
            for field, (old, new) in action["set"].items():
                print(f"    contact {field}: {old}  ->  {new}")
    print(f"  Source: {store.get('source_url')}")


def _decide(client: CRMClient, item_id: str,
            proposal: dict | None, decision: str,
            decisions_path: Path) -> tuple[bool, str]:
    """Mirror of the web app's decide path (same order of operations)."""
    if item_id.startswith("match-"):
        decisions_mod.record_decision(item_id, decision,
                                      path=decisions_path)
        return True, "Confirmation recorded; nothing written to the CRM."
    if decision == "rejected":
        decisions_mod.record_decision(item_id, "rejected",
                                      path=decisions_path)
        return True, "Rejected; nothing written."
    try:
        result = apply_proposal(client, proposal)
    except DriftError as exc:
        return False, f"DRIFT - nothing written, not recorded: {exc}"
    except CRMError as exc:
        return False, f"CRM error - nothing written, not recorded: {exc}"
    decisions_mod.record_decision(item_id, "approved", applied=True,
                                  crm_result=result, path=decisions_path)
    return True, "Approved and written to the CRM."


def main(argv: list[str] | None = None) -> int:
    proposals_path = config.PROPOSALS_JSON
    decisions_path = config.DECISIONS_JSON
    model_path = proposals_path.with_name("review_model.json")

    proposals = {p["id"]: p
                 for p in _load_json(proposals_path) or []}
    model = _load_json(model_path)
    if model is None:
        print("data/review_model.json not found - run the pipeline "
              "first (python -m src.pipeline).")
        return 1
    names = _account_names()

    client = CRMClient()
    me = client.me()
    print(f"Signed in to the CRM as "
          f"{me.get('name') or me.get('email') or me.get('id')}.")
    print("Approvals are written to the CRM immediately. "
          "Rejects write nothing.")

    counts = {"approved": 0, "rejected": 0, "skipped": 0, "failed": 0}

    def queue():
        decided = decisions_mod.load_decisions(decisions_path)
        out = []
        for store in model["stores"]:
            for item in store["items"]:
                if item["id"] not in decided:
                    out.append((store, item))
        return out

    pending = queue()
    print(f"{len(pending)} undecided items.")
    idx = 0
    quit_now = False
    while idx < len(pending) and not quit_now:
        store, item = pending[idx]
        proposal = proposals.get(item["id"])
        _show_item(store, item, proposal, names)
        while True:
            try:
                answer = input(
                    f"[{idx + 1}/{len(pending)}] "
                    "a=approve  A=approve all for this store  "
                    "r=reject  s=skip  q=quit > ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                quit_now = True
                break
            if answer == "q":
                quit_now = True
                break
            if answer == "s":
                counts["skipped"] += 1
                idx += 1
                break
            if answer == "r":
                ok, msg = _decide(client, item["id"], proposal,
                                  "rejected", decisions_path)
                print(f"  -> {msg}")
                counts["rejected"] += 1
                idx += 1
                break
            if answer == "a":
                ok, msg = _decide(client, item["id"], proposal,
                                  "approved", decisions_path)
                print(f"  -> {msg}")
                counts["approved" if ok else "failed"] += 1
                idx += 1
                break
            if answer == "A":
                # Approve every remaining item for this store, each
                # applied and recorded individually; stop the batch
                # on the first failure.
                j = idx
                while j < len(pending) \
                        and pending[j][0]["key"] == store["key"]:
                    s2, i2 = pending[j]
                    ok, msg = _decide(client, i2["id"],
                                      proposals.get(i2["id"]),
                                      "approved", decisions_path)
                    print(f"  {i2['title']}: {msg}")
                    if not ok:
                        counts["failed"] += 1
                        break
                    counts["approved"] += 1
                    j += 1
                idx = j if j > idx else idx + 1
                break
            print("  Please enter a, A, r, s or q.")

    remaining = len(queue())
    print()
    print(f"Done. Approved: {counts['approved']}  "
          f"Rejected: {counts['rejected']}  "
          f"Skipped: {counts['skipped']}  "
          f"Failed: {counts['failed']}  "
          f"Still undecided: {remaining}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
