#!/usr/bin/env python3
"""Export the scraped website locations to an Excel workbook.

Sheet 1 is the scrape exactly as stored (raw address block kept
whole). Sheet 2 is the prepared split (street / city / state / ZIP)
that matching compares against the CRM.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from src.scraper import config

OUT = Path.home() / "workspace" / "your_files" / "bellhaven-website-locations.xlsx"


def write_sheet(ws, header, rows, widths):
    ws.append(header)
    for row in rows:
        ws.append(row)
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"


def main() -> int:
    raw = json.loads(config.OUTPUT_JSON.read_text(encoding="utf-8"))
    clean = json.loads(config.PREPARED_JSON.read_text(encoding="utf-8"))

    wb = Workbook()
    ws1 = wb.active
    ws1.title = "官网抓取（原始）"
    write_sheet(
        ws1,
        ["名称", "地址（原文整块）", "护理类型", "负责人", "电话", "来源页面"],
        [[r.get("name"), r.get("address"),
          "; ".join(r.get("care_offerings") or []),
          r.get("administrator"), r.get("phone"), r.get("source_url")]
         for r in raw],
        [34, 42, 26, 16, 16, 62])

    ws2 = wb.create_sheet("拆分后（用于比对）")
    write_sheet(
        ws2,
        ["名称", "街道", "城市", "州", "ZIP", "护理类型", "电话"],
        [[r.get("name"), r.get("street"), r.get("city"), r.get("state"),
          r.get("zip"), "; ".join(r.get("care_offerings") or []),
          r.get("phone")] for r in clean],
        [34, 34, 18, 8, 12, 26, 16])

    OUT.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUT)
    print(json.dumps({"rows": len(raw), "out": str(OUT)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
