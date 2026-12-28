"""Daily pipeline: the one command a scheduler runs.

    python -m src.pipeline

Steps:
    1. Scrape the website               (src.scraper.run)
    2. Refresh the CRM snapshot         (src.crm.snapshot)
    3. Prepare both inputs              (src.matching.prepare)
    4. Match + build proposals          (src.matching.matcher /
                                         src.matching.proposals)
    5. Drop already-decided items       (src.state.decisions)
    6. Write data/proposals.json for the review app

The pipeline NEVER writes to the CRM. Writing happens only in the
review app, after a human approves a proposal. That separation is
what makes the daily run safe to schedule unattended.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.crm.snapshot import refresh_snapshot  # noqa: E402
from src.matching import matcher, prepare, proposals as proposals_mod  # noqa: E402
from src.review import model as model_mod  # noqa: E402
from src.scraper import config, run as scraper_run  # noqa: E402
from src.state import decisions as decisions_mod  # noqa: E402


def build_proposals(locations_path: Path | None = None,
                    snapshot_path: Path | None = None,
                    decisions_path: Path | None = None,
                    proposals_path: Path | None = None,
                    contacts_path: Path | None = None) -> dict:
    """Steps 3-6: prepare, match, propose, drop decided, write file.

    Works purely on files, so it can run offline against any saved
    snapshot - including the mock CRM's, which is how the end-to-end
    test exercises it.
    """
    locations_path = locations_path or config.OUTPUT_JSON
    snapshot_path = snapshot_path or config.CRM_ACCOUNTS_JSON
    proposals_path = proposals_path or config.PROPOSALS_JSON

    raw_locations = json.loads(locations_path.read_text(encoding="utf-8"))
    raw_accounts = json.loads(snapshot_path.read_text(encoding="utf-8"))
    locations, quarantined = prepare.prepare_locations(raw_locations)
    accounts = prepare.prepare_accounts(raw_accounts)

    classified = matcher.match(locations, accounts)
    contacts = None
    contacts_path = contacts_path or snapshot_path.with_name(
        "crm_contacts.json")
    if contacts_path.exists():
        contacts = json.loads(contacts_path.read_text(encoding="utf-8"))
    built = proposals_mod.build_proposals(classified, contacts)
    decided = decisions_mod.load_decisions(decisions_path)
    open_proposals = decisions_mod.filter_undecided(built, decided)

    proposals_path.write_text(
        json.dumps(open_proposals, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    # The review app's store model: every proposal (decided ones
    # included - decisions are layered on at read time) plus a
    # confirm item per clean match, in the CRM's own card layout.
    parent_id = next((e["parent_id"] for e in classified
                      if e.get("parent_id")), None)
    stores = model_mod.build_stores(
        built, classified, raw_accounts, raw_locations, contacts,
        parent_id)
    scraped = ""
    stamps = [l.get("scraped_at") for l in raw_locations
              if l.get("scraped_at")]
    if stamps:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        latest = datetime.fromisoformat(max(stamps).replace("Z", "+00:00"))
        scraped = latest.astimezone(
            ZoneInfo("America/Chicago")).strftime("%b %d, %Y, ") + latest.strftime("%I:%M %p %Z").lstrip("0")
    proposals_path.with_name("review_model.json").write_text(
        json.dumps({"stores": stores, "scraped": scraped},
                   indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    counts: dict[str, int] = {}
    for entry in classified:
        counts[entry["class"]] = counts.get(entry["class"], 0) + 1
    return {
        "locations": len(locations),
        "locations_quarantined": len(quarantined),
        "accounts": len(accounts),
        "classified": counts,
        "proposals_built": len(built),
        "already_decided": len(built) - len(open_proposals),
        "proposals_open": len(open_proposals),
    }


def main() -> int:
    scraper_run.run()
    refresh_snapshot()
    summary = build_proposals()
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
