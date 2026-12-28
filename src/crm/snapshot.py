"""Pull a full snapshot of the CRM accounts to data/crm_accounts.json.

Run it with:  python -m src.crm.snapshot

The matcher works on this snapshot (plus the scraper's locations),
never on live API calls, so a matching run is reproducible and can
be re-run offline. The snapshot is refreshed at the start of each
pipeline run.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.crm.client import CRMClient  # noqa: E402
from src.scraper import config  # noqa: E402


def refresh_snapshot(client: CRMClient | None = None,
                     out_path: Path | None = None,
                     contacts_path: Path | None = None) -> int:
    """Fetch all accounts (and contacts) and write the snapshots.

    Returns the number of accounts stored. Output is sorted by id so
    two snapshots of the same CRM diff cleanly. Contacts land beside
    the accounts file unless contacts_path says otherwise.
    """
    client = client or CRMClient()
    out_path = out_path or config.CRM_ACCOUNTS_JSON
    accounts = client.list_accounts()
    accounts.sort(key=lambda a: str(a.get("id") or a.get("account_id")))
    out_path.write_text(
        json.dumps(accounts, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    contacts_path = contacts_path or out_path.with_name("crm_contacts.json")
    contacts = client.list_contacts()
    contacts.sort(key=lambda c: str(c.get("contact_id")))
    contacts_path.write_text(
        json.dumps(contacts, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return len(accounts)


def main() -> int:
    count = refresh_snapshot()
    print(json.dumps({"accounts": count,
                      "snapshot": str(config.CRM_ACCOUNTS_JSON)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
