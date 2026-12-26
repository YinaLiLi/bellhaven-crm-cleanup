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
   CRM account no longer on the website.
3. **Review** every proposed change in a small local app, with the
   evidence shown side by side. Nothing is written without approval.
4. **Write back** approved changes through the CRM API, following the
   brief's conventions (`parent_id`, `status`, `note`,
   `duplicate_of_account`, and the CHOW rule for accounts with revenue
   history and outstanding AR).
5. **Re-run daily** - the pipeline is idempotent: already-decided items
   are never re-proposed.

## Evaluation

Each pipeline step is evaluated independently; charts and results
live in [docs/evaluation](docs/evaluation/README.md). Step 1
(scraper): 7 of 7 checks passed, field completeness 34/34 on all
fields.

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
| `src/evaluate.py` | Independent quality checks on the scraper output | **Done** |
| `src/crm/` | API client (token auth) + full account snapshot → `data/crm_accounts.json` | Interface defined |
| `src/matching/` | Classify every location/account (clean / fix / create / inactivate); `rules.py` holds the brief's duplicate + CHOW rules as pure, testable functions | Interface defined |
| `src/state/` | Decisions store: decided proposals are never re-proposed; approved ones are applied exactly once | Interface defined |
| `src/review/` | Local Flask app: evidence side by side, approve/reject, write-back on approval only | Interface defined |
| `src/pipeline.py` | Daily orchestration: scrape → snapshot → match → filter decided → proposals | Interface defined |
| `tests/` | Unit tests for the CHOW / duplicate rules | Cases specified |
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
| `parse.py` | Reads a detail page's `<dt>/<dd>` fields by label, never by position |
| `normalize.py` | Shapes only: whitespace, state case, ZIP (string, ZIP+4 split). Street wording is stored exactly as the page prints it; suffix canonicalization lives in `src/matching/normalize.py` as a compare-time key |
| `schema.py` | Per-record validation; failures are quarantined, never silently stored |
| `store.py` | Deterministic JSON/CSV output (sorted, diff-friendly) |
| `run.py` | Pipeline entry point; ends with a count reconciliation |

Every fetched page is archived verbatim under `data/snapshots/<run>/`
before parsing, and every record carries its `source_url`, so any
value can be traced back to the exact page it came from.

### Run it

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m src.scraper.run     # writes data/locations.json + .csv
.venv/bin/python -m src.evaluate        # independent quality checks
```

A run is only trusted when the counts reconcile:
`discovered == fetched == stored + quarantined`.

## Scraper evaluation

`src/evaluate.py` re-checks the scraper's output independently of the
scraper's own bookkeeping: it re-walks the listing and reconciles the
count, replays the parser over the archived snapshots, cross-checks
listing-card names/cities against detail records, measures per-field
completeness, validates ZIP-prefix/state consistency, scans for
duplicates, and prints spot-check records for a human.

Latest run: **34 communities, all checks passed** (see
`data/locations.json`).
