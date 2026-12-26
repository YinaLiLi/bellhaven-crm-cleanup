# Evaluation

Every step of the pipeline is evaluated independently, against data
the step itself did not produce. Results are charts first, words
second.

## Step 1 - Scraper

![Scraper evaluation](scraper-evaluation.png)

7 of 7 checks passed (`python -m src.evaluate`, run 2026-12-25):

- Count reconciliation: 34 discovered = 34 fetched = 34 stored + 0 quarantined
- No missing communities; snapshot replay reproduces every record exactly
- Listing cross-check: 0 disagreements
- Field completeness: 34/34 on all 8 fields
- ZIP-prefix vs state: all consistent; duplicate scan: none

## Step 2 - Matching

*Pending - added when the matcher is built. Planned: per-class counts
against the hand-labelled golden set for all 34 locations, with
false-create and false-inactivate reported separately.*

## Step 3 - Review + write-back

*Pending - added when the review app is built. Planned: mock-CRM
tests - double-apply performs 0 writes, decided proposals are never
re-proposed, drifted accounts abort instead of overwriting.*
