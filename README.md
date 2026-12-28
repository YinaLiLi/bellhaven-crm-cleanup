# Bellhaven CRM Cleanup

A data-cleanup pipeline for Bellhaven Senior Living (Clipboard Health
Sales Operations Analyst assessment). The company website is the source
of truth for which communities exist; the CRM sandbox has drifted
(stale, duplicated, mislabeled accounts). This project reconciles the
two, with a human approving every change before anything is written
back.

## Pipeline

1. **Scrape** the Bellhaven website for every community
   (name, address, city, state, ZIP, care offerings).
2. **Match** each website community to CRM accounts and classify:
   confident match / match needing a fix / no CRM account yet /
   CRM account no longer on the website. Preparation (splitting the
   scraped address blocks and the CRM's address fields into
   comparable columns) is matching's first internal step, and every
   location is compared against every account - `parent_id` is
   treated as evidence, never as a filter, because a wrong parent
   is one of the faults being fixed.
3. **Review** every proposed change in a small local app, with the
   evidence shown side by side. Nothing is written without approval.
4. **Write back** approved changes through the CRM API, following the
   brief's conventions (`parent_id`, `status`, `note`,
   `duplicate_of_account`, and the CHOW rule for accounts with revenue
   history and outstanding AR).
5. **Re-run daily** - the pipeline is idempotent: already-decided items
   are never re-proposed.

## Evaluation

Each pipeline step is evaluated independently; results live in
[docs/evaluation](docs/evaluation/README.md) as tables. Step 1
(scraper + preparation): all 8 checks passed, 34/34 records. Step 2
(matching): 34/34 locations classified correctly against the mock
CRM's golden set, 0 false creates, 0 false inactivates. Step 3
(review + write-back): all 6 checks passed against the mock CRM.
Steps 2-3 are re-run against the real snapshot once the CRM token
is available.

## Architecture

The project is organised around one rule: **the automated pipeline
never writes to the CRM.** It only prepares proposals; writes happen
solely from the review app after a human approves. That is what makes
the daily run safe to schedule.

```
website ──> src/scraper/ ──> data/locations.json ──┐
                                                    ├──> src/matching/ ──> data/proposals.json
CRM API ──> src/crm/ ──────> data/crm_accounts.json ┘            │
                                                                 v
data/decisions.json <── src/state/ (idempotency)         src/review/ (Flask, local)
                                                                 │ approve
                                                                 v
                                              src/crm/client.py ──> CRM API (PATCH/POST)
```

| Part | Responsibility | Status |
| --- | --- | --- |
| `src/scraper/` | Website → `data/locations.json`; snapshots + manifest as evidence | **Done**, evaluated |
| `src/evaluate.py` | Independent quality checks on the scraper + preparation output | **Done** |
| `src/crm/` | API client (token auth) + full account snapshot → `data/crm_accounts.json` | **Done** - built against the API's OpenAPI spec, exercised against the mock CRM; the real snapshot waits on the API token |
| `src/matching/` | `prepare.py` splits raw inputs into comparable columns; `matcher.py` classifies every location/account (clean / fix / create / inactivate / duplicate); `rules.py` holds the brief's duplicate + CHOW rules as pure, testable functions; `proposals.py` builds the review queue | **Done**, evaluated against the mock golden set |
| `src/state/` | Decisions store: decided proposals are never re-proposed; approved ones are applied exactly once | **Done** |
| `src/review/` | Local Flask app: evidence side by side, approve/reject, write-back on approval only, with a read-check-write drift guard | **Done**, evaluated against the mock CRM |
| `src/pipeline.py` | Daily orchestration: scrape → snapshot → match → filter decided → proposals | **Done** |
| `tools/mock_crm.py` | Test fixture: a local stand-in for the CRM API, seeded with every case the cleanup must handle, plus golden labels | **Done** |
| `tests/` | Unit + integration tests (rules, preparation, matcher, decisions, review/write-back) | **Done**, all passing |
| `.github/workflows/` | Daily schedule config (the pipeline command also runs under plain cron) | Included |

Data files under `data/`: `locations.json` (website truth),
`crm_accounts.json` (CRM snapshot), `proposals.json` (awaiting
review), `decisions.json` (review outcomes). The CRM token is read
from the `BELLHAVEN_CRM_TOKEN` environment variable and is never
committed.

## Scraper

Plain synchronous Python (`requests` + `BeautifulSoup`), split into
small single-purpose modules under `src/scraper/`:

| Module | Job |
| --- | --- |
| `config.py` | Base URL, delays, output paths |
| `fetch.py` | Session, status-aware retries, raw-HTML snapshots, run manifest |
| `discover.py` | Walks the paginated `/communities` listing to find every detail page |
| `parse.py` | Reads a detail page's `<dt>/<dd>` fields by label, never by position. Blocks are stored whole, exactly as printed |
| `schema.py` | Presence validation only; failures are quarantined, never silently stored. Format judgments are not the scraper's job |
| `store.py` | Deterministic JSON/CSV output (sorted, diff-friendly) |
| `run.py` | Pipeline entry point; ends with a count reconciliation |

Every fetched page is archived verbatim under `data/snapshots/<run>/`
before parsing, and every record carries its `source_url`, so any
value can be traced back to the exact page it came from.

The scraper never splits, reshapes or "fixes" what the page prints:
the Address block is stored as one whole text. All format work lives
in matching's preparation step.

## Preparation (inside matching)

`src/matching/prepare.py` turns the raw inputs into structured rows:
it splits each Address block into street / city / state / ZIP
(+ZIP4), derives a `name_key`, and quarantines any block it cannot
split instead of guessing. CRM accounts go through the same
preparation, so both sides reach the comparison in the same shape.
Output: `data/locations_clean.json` (+ `.csv`) and
`data/crm_accounts_prepared.json`; the raw block is carried through
as `address_raw`, and counts must reconcile (input == prepared +
quarantined). Canonical forms used only for comparison (e.g.
street-suffix keys) live in `src/matching/normalize.py` and are
computed at compare time, never stored.

### Run it

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m src.scraper.run        # writes data/locations.json + .csv (raw)
.venv/bin/python -m src.matching.prepare   # writes data/locations_clean.json + .csv
.venv/bin/python -m src.evaluate           # Step 1 checks (scraper + preparation)

# Full pipeline (needs BELLHAVEN_CRM_TOKEN for the snapshot step):
.venv/bin/python -m src.pipeline           # -> data/proposals.json
.venv/bin/python -m src.review.app         # review at localhost:5000

# Everything except the real CRM, against the local mock:
.venv/bin/python tools/mock_crm.py --seed-only
.venv/bin/python -m src.evaluate_matching  # Step 2 checks
.venv/bin/python -m src.evaluate_review    # Step 3 checks
.venv/bin/python tools/e2e_mock.py         # full end-to-end run
.venv/bin/python -m pytest                 # test suite
```

A scraper run is only trusted when the counts reconcile:
`discovered == fetched == stored + quarantined`.

## Evaluation

`src/evaluate.py` re-checks the scraper and preparation outputs
independently of those stages' own bookkeeping: it re-walks the
listing and reconciles the count, replays the parser over the
archived snapshots, cross-checks listing cards against detail
records, verifies every stored value appears word-for-word on its
live page, then checks split completeness, ZIP-prefix/state
consistency, and duplicates. `src/evaluate_matching.py` scores the
matcher against the mock CRM's golden set (per-class results,
false creates / false inactivates counted separately), and
`src/evaluate_review.py` exercises the review app against the mock
CRM (approvals land, rejections write nothing, drift aborts,
decided items are never re-proposed).

Latest runs: **34 communities, all checks passed at every step**
(see `docs/evaluation/`).

## Run the review app

```bash
pip install -r requirements.txt
export BELLHAVEN_CRM_TOKEN=<your token from the assessment start page>
python -m src.review.app        # http://127.0.0.1:5000
```

The same review queue is also available as a terminal app, with the
same apply path and decisions log:

```bash
python -m src.review.cli
```

Each undecided item is shown with the website evidence and the exact
change; `a` approves just that item (written to the CRM immediately),
`A` approves the remaining items for that store, `r` rejects, `s`
skips, `q` quits. Re-running picks up where you left off.

The list groups stores as Needs review (Match with issues / New site /
Inactive site / Duplicate) and Match. Approving an item writes it to
the CRM through the API immediately; rejecting writes nothing. Clean
matches are confirmed from the same screen (a confirmation records
the decision and writes nothing). The **Reset CRM** button in the
top bar restores the sandbox to its original state (see
`src/crm/reset.py`; the API has no delete, so accounts a run created
are inactivated and unlinked, everything else is restored field for
field), clears all decisions, and rebuilds the queue. The same reset
is available headless: `python tools/reset_crm.py [--dry-run]`.
