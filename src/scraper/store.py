"""Output writing: deterministic, diff-friendly files.

Records are sorted by slug and JSON is written with sorted keys and a
fixed indent, so re-running the scraper over unchanged pages produces
a byte-identical file - which is what makes "did anything change?"
answerable with a simple diff.
"""

from __future__ import annotations

import csv
import io
import json

from . import config

CSV_FIELDS = ["slug", "name", "street", "city", "state", "zip", "zip4",
              "care_offerings", "administrator", "phone", "source_url"]


def _sorted(records: list[dict]) -> list[dict]:
    return sorted(records, key=lambda r: r["slug"])


def write_outputs(records: list[dict], quarantined: list[dict],
                  manifest: list[dict]) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    records = _sorted(records)

    config.OUTPUT_JSON.write_text(
        json.dumps(records, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS)
    writer.writeheader()
    for rec in records:
        row = {k: rec.get(k) for k in CSV_FIELDS}
        row["care_offerings"] = "; ".join(rec.get("care_offerings") or [])
        writer.writerow(row)
    config.OUTPUT_CSV.write_text(buf.getvalue(), encoding="utf-8")

    config.QUARANTINE_JSON.write_text(
        json.dumps(quarantined, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    config.MANIFEST_JSON.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
