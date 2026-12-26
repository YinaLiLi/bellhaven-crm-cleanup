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

Scoring follows the Fellegi-Sunter design (1969), kept transparent:
each candidate pair gets an additive score from graded per-field
comparison levels with hand-set, documented weights - no learned
model, no black box, so every score can be explained field by field.
Two thresholds split pairs into three bands (link / possible link /
non-link); the bands order the review queue, they never auto-apply
anything. The margin (best score minus second-best) is recorded as
the uncertainty signal.

Assignment is greedy 1-to-1: each location takes its best account,
each account serves one location. There is deliberately NO general
clustering / transitive closure (it chains unrelated records
together and cannot be explained in one sentence). The one exception
is duplicate detection INSIDE the CRM, which outputs
duplicate-marking proposals - still never a merge.

At this scale (34 x ~120 = 4,080 pairs) every pair is scored, so
pair completeness is 1.0 by construction and no blocking/indexing
stage exists. Research basis: ARCHITECTURE.md.

STATUS: next build step.
"""

from __future__ import annotations


def match(locations: list[dict], accounts: list[dict]) -> list[dict]:
    """Return the classification for every location and CRM account."""
    raise NotImplementedError
