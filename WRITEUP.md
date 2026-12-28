# Writeup - Bellhaven CRM cleanup

**Matching approach.** The website is the source of truth. Every one
of the 34 website communities is compared against every one of the
121 CRM accounts (parent is never used as a filter, because a wrong
parent is one of the things being detected). A pair becomes a
candidate only on address evidence: street must match (after
normalization of directionals and suffixes, e.g. Northwest Ave vs NW
Avenue) together with ZIP, or with the name. The five compared
fields (name, street, city, state, ZIP) classify each pair as a
confident match, a match needing a fix, a website location with no
CRM account, or a Bellhaven-parent account that is no longer on the
website. Field fixes and parent fixes are separate proposals, so
the reviewer can approve one and reject the other.

**Judgment calls, per the brief's rules.** Duplicates: two accounts
are duplicates only when name, street, ZIP *and parent* all agree -
the same address under two different parents is a parent-move
residue, not a duplicate (this also keeps a re-run from flagging
the old + new pair a CHOW leaves behind), and two different
facilities sharing one address are not duplicates either. The
loser gets duplicate_of_account set and is inactivated, since the
API has no merge or delete. Which copy survives is a billing
decision before it is a matching one: a copy carrying revenue AND
outstanding AR survives even if the website matched the other
copy, and if two copies both carry billing, neither is touched -
the pair is flagged in the queue for manual review instead. CHOW is implemented exactly as the SOP states: the
old account is left exactly as it is (revenue and AR stay on it; the
replacement starts at 0), a new account is created from the
website's current data under Bellhaven, and the old account links
to it via chow_current_account. The Bellhaven parent itself is
identified as the root account whose name contains "Bellhaven" -
an explicit assumption for this single-client cleanup. One account
(Bellhaven of Sandusky, $130k revenue) is absent from the website,
but the website's own homepage says it serves 35 communities while
listing 34, so "not listed" is not proof a facility closed; the
review gate exists for exactly this case, and the proposal is
framed for a human decision rather than auto-inactivation.

**Beyond the five fields.** The website's phone number is
reconciled the same way (16 accounts disagreed), and so is the
administrator contact: a different name under the Administrator
title is a different person, never a rename - the old contact is
inactivated and a new one created; on a CHOW the contact is created
on the new account. Care type is deliberately *not* compared: the
CRM uses a controlled vocabulary (Skilled Nursing, Memory Care)
where the website uses marketing labels (Short-Term Rehabilitation
& Nursing, Memory Support); the 19 apparent differences are
vocabulary, not staleness, and would need a mapping table agreed
with the client first.

**Safety.** Nothing is written without a human approval in the
review app; approvals are applied read-check-write (drift aborts
the write), decisions are recorded in an append-only log, and
re-runs never re-propose a decided item. A Reset button restores
the sandbox to its original snapshot for practice runs.

**AI tools.** The system was designed and built with an AI coding
assistant (Muse): architecture, implementation, tests, and this
review UI were produced iteratively, with every rule above reviewed
and several of them (duplicate key, contact handling, CHOW contact
placement, review-UI behaviour) set by the analyst's own decisions
during the review of intermediate results.

**What I would build next.** The care-type vocabulary mapping
(agreed with Bellhaven, then enforced in matching); scheduled daily
runs with a diff report emailed to the reviewer instead of a static
queue; and confidence-scored fuzzy matching for street addresses
(edit-distance candidates) once the address-anchored rules plateau.
