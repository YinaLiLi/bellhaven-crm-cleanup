# Evaluation

Every stage of the pipeline is evaluated independently, against
data the stage itself did not produce, and only on what that stage
is responsible for.

## Step 1a - Scraper (raw output)

**Status: ✓ Succeeded** · Dataset: Bellhaven website communities
(scraped) · Run: 2026-12-25 · Evaluator: `src/evaluate.py`, section A

| Evaluated checks | Successful | Unsuccessful | Success percent |
| --- | --- | --- | --- |
| 5 | 5 | 0 | 100% |

| Status | Expectation | Observed value |
| --- | --- | --- |
| ✓ | Stored + quarantined must equal the number discovered on the website | 34 stored + 0 quarantined = 34 discovered |
| ✓ | Every community listed on the website must have a stored record | 34 of 34 present, none missing |
| ✓ | Re-parsing the archived raw HTML must reproduce the stored raw records exactly | 34 replayed, 0 mismatches |
| ✓ | Listing-card name and city must agree with the detail-page record | 0 disagreements |
| ✓ | Every stored value must appear word-for-word in the visible text of its live page (checked independently of the parser) | all values found verbatim on all 34 pages |

## Step 1b - Preparation (split output)

Preparation is the first internal step of matching
(`src/matching/prepare.py`); it is still evaluated separately, on
its own outputs, so where the code lives does not blur what is
verified.

**Status: ✓ Succeeded** · Run: 2026-12-25 · Evaluator:
`src/evaluate.py`, section B

| Evaluated checks | Successful | Unsuccessful | Success percent |
| --- | --- | --- | --- |
| 3 | 3 | 0 | 100% |

| Status | Expectation | Observed value |
| --- | --- | --- |
| ✓ | Every raw record must come through preparation, split into street / city / state / ZIP | 34 in, 34 prepared, 0 quarantined, none incomplete |
| ✓ | Every ZIP prefix must fall inside its state's USPS range | all 34 consistent |
| ✓ | No community may appear twice (by slug, name+ZIP, or street+ZIP) | no duplicates found |

## Step 2 - Matching

**Status: ✓ Succeeded** · Dataset: mock CRM seeded from the real
website locations (120 synthetic accounts), with golden labels for
all 34 locations · Run: 2026-12-25 · Evaluator:
`src/evaluate_matching.py`

Per-class results (rows: golden class; columns: predicted class):

| Golden class | Predicted clean | Predicted fix | Predicted create | Total |
| --- | --- | --- | --- | --- |
| clean | 18 | 0 | 0 | 18 |
| fix | 0 | 12 | 0 | 12 |
| create | 0 | 0 | 4 | 4 |

| Check | Observed |
| --- | --- |
| Locations classified correctly | 34 of 34 |
| Correct CRM account paired | 34 of 34 |
| Pairwise precision | 1.000 |
| Pairwise recall | 1.000 |
| Fix locations with the right kind of fix (name / fields / re-parent / CHOW) | 12 of 12 |
| Duplicate pairs found, with the right survivor | 3 of 3 |
| CRM-only accounts proposed for inactivation | 5 of 5 |
| False creates | 0 |
| False inactivates | 0 |

The same evaluation will be re-run against a hand-labelled golden
set for all 34 locations once the real CRM snapshot exists; the
mock run proves the machinery, the real run will prove it against
the sandbox's actual drift.

## Step 3 - Review + write-back

**Status: ✓ Succeeded** · Dataset: mock CRM, driven through the
review app's HTTP routes and apply path · Run: 2026-12-25 ·
Evaluator: `src/evaluate_review.py` (also covered by
`tests/test_review_apply.py` and `tools/e2e_mock.py`)

| Evaluated checks | Successful | Unsuccessful | Success percent |
| --- | --- | --- | --- |
| 6 | 6 | 0 | 100% |

| Status | Expectation | Observed value |
| --- | --- | --- |
| ✓ | Approving a proposal lands exactly the proposed change | update_fields, reparent, inactivate and mark_duplicate each verified field-by-field in the mock CRM |
| ✓ | A CHOW approval preserves the old account | new account created under the correct parent; old account's parent, revenue and AR untouched; `chow_current_account` link set |
| ✓ | Applying a create twice creates one account | second apply reports already-applied; exactly 1 matching account exists |
| ✓ | Rejecting a proposal writes nothing | account byte-identical after rejection; the rejection is recorded in the decisions store |
| ✓ | A re-run never re-proposes a decided item | 24 proposals before decisions, 22 after, 0 decided ones re-proposed |
| ✓ | An account that drifted since the snapshot aborts the apply | apply aborted with a drift message; the drifted value was not overwritten; no decision recorded |
