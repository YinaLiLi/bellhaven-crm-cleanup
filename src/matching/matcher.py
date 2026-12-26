"""Match website locations to CRM accounts and classify each one.

Inputs : data/locations.json (scraper output, the source of truth)
         data/crm_accounts.json (CRM snapshot)
Output : proposals (see proposals.py), one per item needing a decision.

Every location and every Bellhaven-parent CRM account lands in exactly
one class:

    matched_clean     - a CRM account matches and needs no change
    matched_fix       - a CRM account matches but something is wrong
                        (wrong parent, outdated name, stale fields)
    location_only     - on the website, no CRM account yet -> propose create
    crm_only          - a CRM account under the Bellhaven parent that is
                        no longer on the website -> propose inactivate

Matching evidence, strongest first: exact ZIP + normalized street,
then fuzzy name similarity within the same city/ZIP area. A location
name does not always start with "Bellhaven" (e.g. "Amberly Manor",
"The Arbors at Bellhaven - Dayton"), so name matching never assumes
the prefix.

STATUS: next build step.
"""

from __future__ import annotations


def match(locations: list[dict], accounts: list[dict]) -> list[dict]:
    """Return the classification for every location and CRM account."""
    raise NotImplementedError
