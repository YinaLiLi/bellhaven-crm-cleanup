"""Central configuration for the Bellhaven scraper.

Everything that might change between environments (base URL, delays,
output locations) lives here so the rest of the code stays free of
magic values.
"""

from pathlib import Path

BASE_URL = "https://analyst-assessment-production.up.railway.app"
LISTING_PATH = "/communities"

# Politeness / robustness of fetching. The site is tiny, so we fetch
# sequentially with a short pause between requests.
REQUEST_DELAY_SECONDS = 0.5
REQUEST_TIMEOUT_SECONDS = 20
MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = 1.0  # multiplied by 2**attempt, plus jitter

USER_AGENT = (
    "BellhavenCRMScraper/1.0 (take-home assessment; contact: repo owner)"
)

# Output layout (all paths relative to the project root).
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
SNAPSHOT_DIR = DATA_DIR / "snapshots"
OUTPUT_JSON = DATA_DIR / "locations.json"
OUTPUT_CSV = DATA_DIR / "locations.csv"
QUARANTINE_JSON = DATA_DIR / "quarantine.json"
MANIFEST_JSON = DATA_DIR / "manifest.json"

# Preparation outputs (matching's first step; split columns live
# here, never in the scraper's own output).
PREPARED_JSON = DATA_DIR / "locations_clean.json"
PREPARED_CSV = DATA_DIR / "locations_clean.csv"
PREPARE_QUARANTINE_JSON = DATA_DIR / "prepare_quarantine.json"
ACCOUNTS_PREPARED_JSON = DATA_DIR / "crm_accounts_prepared.json"

# CRM / matching / review data files.
CRM_ACCOUNTS_JSON = DATA_DIR / "crm_accounts.json"
CRM_CONTACTS_JSON = DATA_DIR / "crm_contacts.json"
PROPOSALS_JSON = DATA_DIR / "proposals.json"
DECISIONS_JSON = DATA_DIR / "decisions.json"
