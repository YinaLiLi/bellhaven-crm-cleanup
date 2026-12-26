"""Pull a full snapshot of the CRM accounts to data/crm_accounts.json.

The matcher works on this snapshot (plus the scraper's locations.json),
never on live API calls, so a matching run is reproducible and can be
re-run offline. The snapshot is refreshed at the start of each
pipeline run.
"""

from __future__ import annotations


def refresh_snapshot() -> int:
    """Fetch all accounts via the CRM client and write the snapshot.

    Returns the number of accounts stored.
    """
    raise NotImplementedError
