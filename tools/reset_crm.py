"""Reset the CRM sandbox to its original state (one click).

    python tools/reset_crm.py [--dry-run]

Restores the CRM from data/original/ (see src/crm/reset.py for how),
clears the review decisions, refreshes the local snapshot and
re-runs the pipeline, so the review app opens on a fresh queue.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.crm.client import CRMClient  # noqa: E402
from src.crm.reset import reset_crm  # noqa: E402


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    data = Path(__file__).resolve().parents[1] / "data"
    accounts_original = json.loads(
        (data / "original" / "crm_accounts_original.json")
        .read_text(encoding="utf-8"))
    contacts_original = json.loads(
        (data / "original" / "crm_contacts_original.json")
        .read_text(encoding="utf-8"))
    client = CRMClient()
    report = reset_crm(client, accounts_original, contacts_original,
                       dry_run=dry_run)
    print(json.dumps(report, indent=2))
    if not dry_run:
        from src import pipeline
        from src.crm.snapshot import refresh_snapshot
        from src.state import decisions as decisions_mod
        decisions_mod.clear_decisions()
        refresh_snapshot(client)
        print(json.dumps(pipeline.build_proposals(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
