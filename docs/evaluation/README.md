# Evaluation

Every step of the pipeline is evaluated independently, against data
the step itself did not produce.

## Step 1 - Scraper

**Status: ✓ Succeeded** · Dataset: Bellhaven website communities
(scraped) · Run: 2026-12-25 · Evaluator: `src/evaluate.py`
(independent of the scraper)

| Evaluated checks | Successful | Unsuccessful | Success percent |
| --- | --- | --- | --- |
| 8 | 8 | 0 | 100% |

| Status | Expectation | Observed value |
| --- | --- | --- |
| ✓ | Stored + quarantined must equal the number discovered on the website | 34 stored + 0 quarantined = 34 discovered |
| ✓ | Every community listed on the website must have a stored record | 34 of 34 present, none missing |
| ✓ | Re-parsing the archived raw HTML must reproduce the stored records exactly | 34 replayed, 0 mismatches |
| ✓ | Listing-card name and city must agree with the detail-page record | 0 disagreements |
| ✓ | Every record must carry all 8 fields (name, street, city, state, ZIP, care offerings, administrator, phone) | 34/34 on every field |
| ✓ | Every ZIP prefix must fall inside its state's USPS range | all 34 consistent |
| ✓ | No community may appear twice (by slug, name+ZIP, or street+ZIP) | no duplicates found |
| ✓ | Every stored value must appear word-for-word in the visible text of its live page (checked independently of the parser) | all values found verbatim on all 34 pages |

## Step 2 - Matching

*Pending - added when the matcher is built. Planned: per-class counts
against the hand-labelled golden set for all 34 locations, with
false-create and false-inactivate reported separately.*

## Step 3 - Review + write-back

*Pending - added when the review app is built. Planned: mock-CRM
tests - double-apply performs 0 writes, decided proposals are never
re-proposed, drifted accounts abort instead of overwriting.*
