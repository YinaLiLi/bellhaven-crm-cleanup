"""Step 2 evaluation: the matcher, scored against a golden set.

Run it with:  python -m src.evaluate_matching

The mock CRM's seed (tools/mock_crm.py) is built from the real
website locations and ships with golden labels: for every one of
the 34 locations, the correct class (clean / fix / create), the
correct CRM account, and the kinds of fix required; plus the
duplicate pairs and the CRM-only accounts. This harness runs
preparation + matching + proposal building over that data and
reports, as tables:

- per-class results across the four business classes,
- whether each fix location got the right KIND of fix,
- duplicate detection (survivor and loser),
- false creates and false inactivates, counted separately - they
  are the expensive errors: a false create duplicates a facility in
  the CRM, a false inactivate can switch off a live account.

Exit code is non-zero if anything disagrees with the golden set.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from mock_crm import build_seed  # noqa: E402
from src.matching import matcher, prepare, proposals as proposals_mod  # noqa: E402
from src.scraper import config  # noqa: E402

def _update_set(p: dict) -> dict:
    merged: dict = {}
    for a in p["actions"]:
        if a["op"] == "update":
            merged.update(a["set"])
    return merged


def _fix_kinds(props: list[dict]) -> set[str]:
    kinds = set()
    for p in props:
        if p["problem"] != "needs_fix":
            continue
        fields = set(_update_set(p)) - {"parent_id",
                                         "chow_current_account"}
        if fields:
            kinds.add("name" if fields == {"name"} else "fields")
        if any(a["op"] == "create" for a in p["actions"]):
            kinds.add("parent_chow")
        elif "parent_id" in _update_set(p):
            kinds.add("parent")
    return kinds


def main() -> int:
    raw_locations = json.loads(config.OUTPUT_JSON.read_text(encoding="utf-8"))
    locations, _ = prepare.prepare_locations(raw_locations)
    seed_accounts, golden, _seed_contacts = build_seed(locations)
    accounts = prepare.prepare_accounts(seed_accounts)

    classified = matcher.match(locations, accounts)
    props = proposals_mod.build_proposals(classified)
    props_by_slug: dict[str, list[dict]] = {}
    for p in props:
        slug = (p["match"].get("location") or {}).get("slug")
        if slug:
            props_by_slug.setdefault(slug, []).append(p)

    by_slug = {c["location"]["slug"]: c for c in classified
               if c.get("location")}
    confusion: Counter = Counter()
    pairing_wrong, fix_wrong = [], []
    for slug, want in golden["locations"].items():
        got = by_slug[slug]
        got_class = {"matched_clean": "clean",
                     "matched_fix": "fix",
                     "location_only": "create"}[got["class"]]
        confusion[(want["class"], got_class)] += 1
        got_acct = got["account"]["id"] if got.get("account") else None
        if got_acct != want["account_id"]:
            pairing_wrong.append(
                f"{slug}: golden {want['account_id']}, got {got_acct}")
        if want["class"] == "fix":
            got_kinds = _fix_kinds(props_by_slug.get(slug, []))
            if got_kinds != set(want["fix_kinds"]):
                fix_wrong.append(
                    f"{slug}: golden {sorted(want['fix_kinds'])}, "
                    f"got {sorted(got_kinds)}")

    dup_props = {p["match"]["account_id"]: p["match"]["survivor_id"]
                 for p in props if p["problem"] == "duplicate"}
    dup_want = {d["loser"]: d["survivor"] for d in golden["duplicates"]}
    inact = {p["match"]["account_id"] for p in props
             if p["problem"] == "not_on_website"}
    inact_want = set(golden["crm_only"])
    creates = {p["match"]["location"]["slug"] for p in props
               if p["problem"] == "missing_in_crm"}
    creates_want = {s for s, g in golden["locations"].items()
                    if g["class"] == "create"}
    false_creates = sorted(creates - creates_want)
    false_inacts = sorted(inact - inact_want)

    classes = ("clean", "fix", "create")
    total = len(golden["locations"])
    correct = sum(confusion[(c, c)] for c in classes)

    # Pairwise precision / recall over location <-> account pairings,
    # the standard headline metrics for record linkage.
    predicted_pairs = {
        (slug, c["account"]["id"]) for slug, c in by_slug.items()
        if c.get("account")}
    golden_pairs = {
        (slug, g["account_id"]) for slug, g in golden["locations"].items()
        if g["account_id"]}
    tp = len(predicted_pairs & golden_pairs)
    precision = tp / len(predicted_pairs) if predicted_pairs else 1.0
    recall = tp / len(golden_pairs) if golden_pairs else 1.0

    print("## Step 2 - Matching (mock CRM, golden set of 34 locations)\n")
    print("| Golden class | Predicted clean | Predicted fix | "
          "Predicted create | Total |")
    print("| --- | --- | --- | --- | --- |")
    for c in classes:
        row = [confusion[(c, p)] for p in classes]
        print(f"| {c} | {row[0]} | {row[1]} | {row[2]} | "
              f"{sum(row)} |")
    print()
    print("| Check | Observed |")
    print("| --- | --- |")
    print(f"| Locations classified correctly | {correct} of {total} |")
    print(f"| Correct CRM account paired | "
          f"{total - len(pairing_wrong)} of {total} |")
    print(f"| Pairwise precision | {precision:.3f} |")
    print(f"| Pairwise recall | {recall:.3f} |")
    print(f"| Fix locations with the right kind of fix | "
          f"{sum(1 for g in golden['locations'].values() if g['class'] == 'fix') - len(fix_wrong)} "
          f"of {sum(1 for g in golden['locations'].values() if g['class'] == 'fix')} |")
    print(f"| Duplicate pairs found (right survivor) | "
          f"{sum(1 for k, v in dup_want.items() if dup_props.get(k) == v)} "
          f"of {len(dup_want)} |")
    print(f"| CRM-only accounts proposed for inactivation | "
          f"{len(inact & inact_want)} of {len(inact_want)} |")
    print(f"| False creates | {len(false_creates)} |")
    print(f"| False inactivates | {len(false_inacts)} |")

    problems = pairing_wrong + fix_wrong + false_creates + false_inacts
    if dup_props != dup_want:
        problems.append(f"duplicates: golden {dup_want}, got {dup_props}")
    if inact != inact_want:
        problems.append(
            f"inactivates: golden {sorted(inact_want)}, "
            f"got {sorted(inact)}")
    if correct != total:
        problems.append(f"class confusion: {dict(confusion)}")
    if problems:
        print("\nDISAGREEMENTS:")
        for p in problems:
            print(f"- {p}")
        return 1
    print("\nAll Step 2 checks agree with the golden set.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
