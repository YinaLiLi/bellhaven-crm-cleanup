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

Matching is two steps, deliberately plain:

Step 1 - scope by parent_id. Accounts under the Bellhaven parent
account are the candidate pool. (Accounts whose parent is wrong are
exactly one of the fix classes, so step 2 also looks at accounts
whose name/address clearly belong to a Bellhaven location but whose
parent_id points elsewhere.)

Step 2 - recognise by name + address. Each location is compared
against the pool on normalised name, street, city, state and ZIP,
and lands in one of three outcomes:

    clear      ZIP and street agree, name agrees (allowing the
               variations below) -> the same facility
    unsure     close but something is off (renamed, street differs
               slightly, two candidates look alike) -> flagged for
               the reviewer, with the field-by-field comparison
               attached as evidence
    no match   nothing in the pool is this location

There is no weighted scoring model and no learned weights - the
comparison results themselves are the evidence, which keeps every
decision explainable in one sentence. (The three outcomes are the
link / possible-link / non-link bands of Fellegi & Sunter 1969,
implemented as a checklist instead of arithmetic - see
ARCHITECTURE.md.)

A location name does not always start with "Bellhaven" (e.g.
"Amberly Manor", "The Arbors at Bellhaven - Dayton"), so name
matching never assumes the prefix.

Assignment is greedy 1-to-1: each location takes its best account,
each account serves one location. There is deliberately NO general
clustering / transitive closure (it chains unrelated records
together and cannot be explained in one sentence). The one exception
is duplicate detection INSIDE the CRM, which outputs
duplicate-marking proposals - still never a merge.

At this scale (34 x ~120 = 4,080 pairs) every pair is compared, so
pair completeness is 1.0 by construction and no blocking/indexing
stage exists. Research basis: ARCHITECTURE.md.

STATUS: next build step.
"""

from __future__ import annotations


def match(locations: list[dict], accounts: list[dict]) -> list[dict]:
    """Return the classification for every location and CRM account."""
    raise NotImplementedError
