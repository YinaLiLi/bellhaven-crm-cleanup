"""Pipeline entry point: discover -> fetch -> parse -> validate ->
dedupe -> store. The output is the page's own content, preserved;
splitting and formatting happen later, in matching's preparation
step (src/matching/prepare.py).

Run it with:  python -m src.scraper.run

The run prints a reconciliation line at the end. The pipeline is only
"done" when the counts agree:

    discovered == fetched == stored + quarantined

Anything else means a page or a record went missing somewhere and the
run must be investigated before its output is trusted.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from . import config
from .discover import discover_detail_urls
from .fetch import Fetcher
from .parse import parse_detail_page
from .schema import validate_record
from .store import write_outputs


def run() -> dict:
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    fetcher = Fetcher(snapshot_dir=config.SNAPSHOT_DIR / run_id)

    urls = discover_detail_urls(fetcher)
    records, quarantined = [], []
    seen_slugs: set[str] = set()

    for url in urls:
        result = fetcher.get(url)
        rec = parse_detail_page(result.html, url)
        rec["scraped_at"] = datetime.now(timezone.utc).isoformat()
        problems = validate_record(rec)
        if rec["slug"] in seen_slugs:
            problems.append(f"duplicate slug in one run: {rec['slug']}")
        seen_slugs.add(rec["slug"])
        if problems:
            quarantined.append({"record": rec, "problems": problems})
        else:
            records.append(rec)
        fetcher.pause()

    write_outputs(records, quarantined, fetcher.manifest)

    summary = {
        "run_id": run_id,
        "discovered": len(urls),
        "fetched": len([m for m in fetcher.manifest
                        if "/communities/" in m["url"]]),
        "stored": len(records),
        "quarantined": len(quarantined),
    }
    summary["reconciled"] = (
        summary["discovered"] == summary["fetched"]
        == summary["stored"] + summary["quarantined"]
    )
    print(json.dumps(summary, indent=2))
    if not summary["reconciled"]:
        raise SystemExit("RECONCILIATION FAILED - do not trust this run")
    return summary


if __name__ == "__main__":
    run()
