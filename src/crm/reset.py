"""Reset the CRM sandbox to its original state.

The API has no delete and no native reset endpoint, so the reset
is a restore from the pristine snapshot taken before any writes
(data/original/):

- every original account/contact whose fields differ from the
  original is PATCHed back, field for field;
- accounts and contacts that a cleanup run CREATED cannot be
  deleted through this API: they are inactivated (and unlinked),
  with a note saying so;
- decisions are not touched here; callers clear them as part of
  the reset (see the review app's /api/reset and tools/reset_crm.py).
"""

from __future__ import annotations

from .client import CRMClient

ACCOUNT_FIELDS = (
    "name", "street", "city", "state", "zip", "parent_id", "status",
    "note", "phone", "care_type", "lifetime_revenue", "outstanding_ar",
    "duplicate_of_account", "chow_current_account",
)
CONTACT_FIELDS = ("account_id", "name", "title", "email", "phone",
                  "is_active")
RESET_NOTE = ("Inactivated by CRM reset: this record was created by "
              "a cleanup run and the API has no delete.")


def _plain_accounts(records):
    from src.crm.client import _plain
    return {(r.get("account_id") or r.get("id")): _plain(r)
            for r in records}


def reset_crm(client: CRMClient, accounts_original: list,
              contacts_original: list, dry_run: bool = False) -> dict:
    """Restore the CRM to the original snapshot. Returns a report."""
    report = {"accounts_restored": 0, "accounts_neutralized": 0,
              "contacts_restored": 0, "contacts_deactivated": 0,
              "unchanged": 0, "dry_run": dry_run}
    original = _plain_accounts(accounts_original)
    current = _plain_accounts(client.list_accounts())

    for acct_id, orig in original.items():
        cur = current.get(acct_id)
        if cur is None:
            continue  # an original account is never deletable either
        diff = {f: orig.get(f) for f in ACCOUNT_FIELDS
                if cur.get(f) != orig.get(f)}
        if diff:
            report["accounts_restored"] += 1
            if not dry_run:
                client.update_account(acct_id, diff)
        else:
            report["unchanged"] += 1
    for acct_id, cur in current.items():
        if acct_id in original:
            continue
        diff = {}
        if cur.get("status") != "Inactive":
            diff["status"] = "Inactive"
        if cur.get("duplicate_of_account"):
            diff["duplicate_of_account"] = None
        if cur.get("chow_current_account"):
            diff["chow_current_account"] = None
        if cur.get("note") != RESET_NOTE:
            diff["note"] = RESET_NOTE
        if diff:
            report["accounts_neutralized"] += 1
            if not dry_run:
                client.update_account(acct_id, diff)

    orig_contacts = {c["contact_id"]: c for c in contacts_original}
    cur_contacts = {c["contact_id"]: c for c in client.list_contacts()}
    for cid, orig in orig_contacts.items():
        cur = cur_contacts.get(cid)
        if cur is None:
            continue
        diff = {f: orig.get(f) for f in CONTACT_FIELDS
                if cur.get(f) != orig.get(f)}
        if diff:
            report["contacts_restored"] += 1
            if not dry_run:
                client.update_contact(cid, diff)
    for cid, cur in cur_contacts.items():
        if cid not in orig_contacts and cur.get("is_active", True):
            report["contacts_deactivated"] += 1
            if not dry_run:
                client.update_contact(cid, {"is_active": False})
    return report


