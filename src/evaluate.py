"""Independent evaluation of the scraper's output.

Run it with:  python -m src.evaluate

This script does NOT trust the scraper's own bookkeeping. It re-checks
the output (data/locations.json) from independent directions:

1. Count reconciliation - independently re-walk the listing pages and
   count detail links; compare against stored + quarantined records.
2. Snapshot replay - re-parse the archived raw HTML snapshots offline
   and confirm the stored records are exactly what the parser produces
   from those bytes (proves the output is reproducible from evidence).
3. Listing cross-check - the name/city shown on each listing card must
   agree with the detail-page record for the same community.
4. Field completeness - per-field fill rates; a silent drop in any
   field is how selector breakage first shows up.
5. ZIP/state consistency - the ZIP's 3-digit prefix must fall inside
   the range the USPS assigns to the record's state.
6. Duplicate scan - no two records may share a slug, a
   (name, ZIP) pair, or a (street, ZIP) pair.
7. Page verbatim - every stored field value must appear word-for-word
   in the visible text of its live detail page. This check shares no
   code with the parser, so it catches systematic extraction errors
   (wrong field, rewritten wording) that checks 1-6 cannot see.
8. Spot check - prints a few full records for a human to eyeball
   against their source pages.

Exit code is non-zero if any check fails.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.scraper import config  # noqa: E402
from src.scraper.normalize import normalize_record  # noqa: E402
from src.scraper.parse import parse_detail_page  # noqa: E402

# USPS 3-digit ZIP prefix ranges by state (abridged to the states this
# site uses, plus common neighbours; an unknown state is a warning,
# a known state with an out-of-range prefix is a failure).
ZIP_PREFIX_RANGES = {
    "OH": [(430, 458)], "MI": [(480, 499)], "PA": [(150, 196)],
    "IN": [(460, 479)], "KY": [(400, 427)], "WV": [(247, 268)],
    "NY": [(5, 5), (100, 149)], "IL": [(600, 629)], "WI": [(530, 549)],
    "MN": [(550, 567)], "IA": [(500, 528)], "MO": [(630, 658)],
    "TN": [(370, 385)], "GA": [(300, 319), (398, 399)],
    "NC": [(270, 289)], "SC": [(290, 299)], "VA": [(201, 201), (220, 246)],
    "MD": [(206, 219)], "DE": [(197, 199)], "NJ": [(70, 89)],
    "CT": [(60, 69)], "MA": [(10, 27)], "TX": [(750, 799), (885, 885)],
    "FL": [(320, 349)], "CA": [(900, 961)], "AZ": [(850, 865)],
    "CO": [(800, 816)], "WA": [(980, 994)], "OR": [(970, 979)],
}


def check(name: str, ok: bool, detail: str, failures: list):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    if not ok:
        failures.append(name)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def independent_listing_walk() -> dict[str, dict]:
    """Re-walk listing pages with fresh code; return slug -> card info."""
    session = requests.Session()
    session.headers.update({"User-Agent": config.USER_AGENT})
    cards: dict[str, dict] = {}
    page = 1
    while True:
        url = (f"{config.BASE_URL}{config.LISTING_PATH}" if page == 1
               else f"{config.BASE_URL}{config.LISTING_PATH}?page={page}")
        html = session.get(url, timeout=20).text
        soup = BeautifulSoup(html, "html.parser")
        new = 0
        for card in soup.select(".card"):
            a = card.select_one("h3 a[href]")
            if not a:
                continue
            slug = a["href"].rstrip("/").rsplit("/", 1)[-1]
            if slug in cards:
                continue
            city_el = card.select_one(".city")
            cards[slug] = {
                "name": a.get_text(strip=True),
                "city_line": city_el.get_text(strip=True) if city_el else "",
            }
            new += 1
        if new == 0:
            break
        page += 1
    return cards


def main() -> int:
    failures: list[str] = []
    records = load_json(config.OUTPUT_JSON)
    quarantined = load_json(config.QUARANTINE_JSON)
    manifest = load_json(config.MANIFEST_JSON)
    by_slug = {r["slug"]: r for r in records}

    # 1. Count reconciliation against an independent listing walk.
    cards = independent_listing_walk()
    check("count_reconciliation",
          len(cards) == len(records) + len(quarantined),
          f"listing links={len(cards)} stored={len(records)} "
          f"quarantined={len(quarantined)}", failures)
    missing = sorted(set(cards) - set(by_slug)
                     - {q['record']['slug'] for q in quarantined})
    check("no_missing_communities", not missing,
          f"missing slugs: {missing or 'none'}", failures)

    # 2. Snapshot replay: re-parse archived detail pages, compare.
    snap_dir = sorted((config.SNAPSHOT_DIR).iterdir())[-1]
    replayed = {}
    for entry in manifest:
        if "/communities/" not in entry["url"]:
            continue
        html = (snap_dir / entry["snapshot"]).read_text(encoding="utf-8")
        rec = normalize_record(parse_detail_page(html, entry["url"]))
        replayed[rec["slug"]] = rec
    mismatches = []
    for slug, stored in by_slug.items():
        rep = replayed.get(slug)
        if rep is None:
            mismatches.append(f"{slug}: no snapshot")
            continue
        for key in ("name", "street", "city", "state", "zip",
                    "care_offerings", "phone"):
            if stored.get(key) != rep.get(key):
                mismatches.append(f"{slug}.{key}: stored={stored.get(key)!r} "
                                  f"replayed={rep.get(key)!r}")
    check("snapshot_replay", not mismatches,
          f"{len(replayed)} snapshots replayed, "
          f"mismatches: {mismatches[:5] or 'none'}", failures)

    # 3. Listing cross-check: card name and city vs detail record.
    cross = []
    for slug, card in cards.items():
        rec = by_slug.get(slug)
        if rec is None:
            continue
        if card["name"] != rec["name"]:
            cross.append(f"{slug}: card name {card['name']!r} "
                         f"!= detail {rec['name']!r}")
        if rec["city"] and rec["city"] not in card["city_line"]:
            cross.append(f"{slug}: detail city {rec['city']!r} "
                         f"not in card line {card['city_line']!r}")
    check("listing_cross_check", not cross,
          f"disagreements: {cross[:5] or 'none'}", failures)

    # 4. Field completeness.
    fields = ["name", "street", "city", "state", "zip",
              "care_offerings", "administrator", "phone"]
    rates = {}
    for f in fields:
        filled = sum(1 for r in records if r.get(f))
        rates[f] = f"{filled}/{len(records)}"
    incomplete = [f for f in fields
                  if not all(r.get(f) for r in records)]
    check("field_completeness", not incomplete,
          f"fill rates {rates}; incomplete: {incomplete or 'none'}",
          failures)

    # 5. ZIP/state prefix consistency.
    bad_zip = []
    for r in records:
        ranges = ZIP_PREFIX_RANGES.get(r["state"])
        if ranges is None:
            continue
        prefix = int(r["zip"][:3])
        if not any(lo <= prefix <= hi for lo, hi in ranges):
            bad_zip.append(f"{r['slug']}: {r['state']} {r['zip']}")
    check("zip_state_consistency", not bad_zip,
          f"out-of-range: {bad_zip or 'none'}", failures)

    # 6. Duplicate scan.
    dup_slug = [s for s, n in Counter(r["slug"] for r in records).items()
                if n > 1]
    dup_name_zip = [k for k, n in
                    Counter((r["name_key"], r["zip"]) for r in records).items()
                    if n > 1]
    dup_addr = [k for k, n in
                Counter((r["street"], r["zip"]) for r in records).items()
                if n > 1]
    check("duplicate_scan",
          not (dup_slug or dup_name_zip or dup_addr),
          f"slug={dup_slug} name+zip={dup_name_zip} addr={dup_addr}",
          failures)

    # 7. Page verbatim: stored values vs the live page's visible text.
    # Deliberately independent of the parser: fetch each detail page,
    # flatten it to visible text, and require every stored value to
    # appear word-for-word.
    session = requests.Session()
    session.headers.update({"User-Agent": config.USER_AGENT})
    verbatim_bad = []
    for r in records:
        html = session.get(r["source_url"], timeout=20).text
        text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        values = [r["name"], r["street"],
                  f"{r['city']}, {r['state']} {r['zip']}",
                  r["administrator"], r["phone"], *r["care_offerings"]]
        for v in values:
            if v and v not in text:
                verbatim_bad.append(f"{r['slug']}: {v!r} not on page")
    check("page_verbatim", not verbatim_bad,
          f"values not found verbatim on their pages: "
          f"{verbatim_bad[:5] or 'none'}", failures)

    # 8. Spot check for the human.
    print("\n--- Spot check (compare against the source pages) ---")
    for r in records[:3] + records[-2:]:
        print(f"{r['name']} | {r['street']}, {r['city']}, {r['state']} "
              f"{r['zip']} | {'; '.join(r['care_offerings'])} | "
              f"{r['source_url']}")
        if r["phone"] and not re.match(r"^\(\d{3}\) \d{3}-\d{4}$", r["phone"]):
            print(f"  note: unusual phone format {r['phone']!r}")

    print(f"\n=== {'ALL CHECKS PASSED' if not failures else 'FAILED: ' + ', '.join(failures)} ===")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
