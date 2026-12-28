"""Preparation: the first internal step of matching.

Run it with:  python -m src.matching.prepare

Matching compares structured fields (name, street, city, state, ZIP),
but neither input arrives in that shape:

- The scraper stores each community's Address block whole, exactly as
  the page prints it ("210 Orchard Lane\nMaplewood, OH 44280").
  Splitting that block into street / city / state / ZIP columns is
  format work, and format work is preparation's job - never the
  scraper's.
- A CRM account may carry split address fields, or a single address
  block; preparation puts both sources into the same shape.

A block that does not split cleanly is not guessed at: the record
goes to the preparation quarantine with the reason, and the counts
must reconcile (input == prepared + quarantined).

Raw records are never modified: the original block is carried through
as `address_raw`, and every derived value can be recomputed from the
raw inputs at any time. Canonical forms used only for comparison
(e.g. street-suffix keys) live in `src/matching/normalize.py` and are
computed at compare time, never stored.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.matching.normalize import name_key  # noqa: E402
from src.scraper import config  # noqa: E402

_CITY_STATE_ZIP = re.compile(
    r"^(?P<city>.+?),\s*(?P<state>[A-Za-z]{2})\s+"
    r"(?P<zip>\d{5})(?:-(?P<zip4>\d{4}))?$")


def split_address(address: str | None) -> dict:
    """Split a whole address block into columns.

    Returns street/city/state/zip/zip4; parts that do not match the
    expected shape stay None so the caller can quarantine the record
    instead of storing a guess.
    """
    parts = {"street": None, "city": None, "state": None,
             "zip": None, "zip4": None}
    if not address:
        return parts
    lines = [ln.strip() for ln in address.split("\n") if ln.strip()]
    if len(lines) >= 2:
        parts["street"] = lines[0]
        m = _CITY_STATE_ZIP.match(lines[-1])
        if m:
            parts.update(m.groupdict())
            parts["state"] = parts["state"].upper()
    return parts


def prepare_location(raw: dict) -> tuple[dict, list[str]]:
    """Put one raw scraped record into comparison shape."""
    parts = split_address(raw.get("address"))
    problems = [f"could not split {k}" for k in
                ("street", "city", "state", "zip") if not parts[k]]
    rec = {
        "slug": raw.get("slug"),
        "name": raw.get("name"),
        "name_key": name_key(raw.get("name")),
        **parts,
        "address_raw": raw.get("address"),
        "care_offerings": raw.get("care_offerings") or [],
        "administrator": raw.get("administrator"),
        "phone": raw.get("phone"),
        "source_url": raw.get("source_url"),
    }
    return rec, problems


def prepare_locations(raw_records: list[dict]) -> tuple[list[dict], list[dict]]:
    """Prepare every scraped record; unsplittable ones are quarantined."""
    prepared, quarantined = [], []
    for raw in raw_records:
        rec, problems = prepare_location(raw)
        if problems:
            quarantined.append({"record": rec, "problems": problems})
        else:
            prepared.append(rec)
    prepared.sort(key=lambda r: r["slug"])
    return prepared, quarantined


def prepare_account(account: dict) -> dict:
    """Put one raw CRM account into comparison shape.

    Split address fields are used when present; a single `address`
    block is split the same way as a website record. The original
    account is carried through untouched as `raw`, because proposals
    and the drift check must speak about the CRM's own values.
    """
    # The live API names these fields billing_* and the id account_id
    # (Salesforce-style); the mock uses the plain names. Accept both.
    street = account.get("street") or account.get("billing_street")
    city = account.get("city") or account.get("billing_city")
    state = account.get("state") or account.get("billing_state")
    zip5 = account.get("zip") or account.get("billing_zip")
    zip4 = account.get("zip4")
    if not (street and city and state and zip5) and account.get("address"):
        parts = split_address(account["address"])
        street = street or parts["street"]
        city = city or parts["city"]
        state = state or parts["state"]
        zip5 = zip5 or parts["zip"]
        zip4 = zip4 or parts["zip4"]
    if zip5 is not None:
        zip5 = str(zip5).strip()
        if "-" in zip5:
            zip5, _, extra = zip5.partition("-")
            zip4 = zip4 or (extra or None)
    return {
        "id": account.get("id") or account.get("account_id"),
        "name": account.get("name"),
        "name_key": name_key(account.get("name")),
        "street": street,
        "city": city,
        "state": state.upper() if isinstance(state, str) else state,
        "zip": zip5,
        "zip4": zip4,
        "parent_id": account.get("parent_id"),
        "status": account.get("status"),
        "note": account.get("note"),
        "lifetime_revenue": account.get("lifetime_revenue"),
        "outstanding_ar": account.get("outstanding_ar"),
        "duplicate_of_account": account.get("duplicate_of_account"),
        "chow_current_account": account.get("chow_current_account"),
        "raw": account,
    }


def prepare_accounts(accounts: list[dict]) -> list[dict]:
    """Prepare every CRM account, keeping the snapshot's order by id."""
    prepared = [prepare_account(a) for a in accounts]
    prepared.sort(key=lambda a: str(a["id"]))
    return prepared


def main() -> int:
    raw_records = json.loads(config.OUTPUT_JSON.read_text(encoding="utf-8"))
    prepared, quarantined = prepare_locations(raw_records)

    config.PREPARED_JSON.write_text(
        json.dumps(prepared, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    fields = ["slug", "name", "street", "city", "state", "zip", "zip4",
              "care_offerings", "administrator", "phone", "source_url"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    for rec in prepared:
        row = {k: rec.get(k) for k in fields}
        row["care_offerings"] = "; ".join(rec["care_offerings"])
        writer.writerow(row)
    config.PREPARED_CSV.write_text(buf.getvalue(), encoding="utf-8")
    config.PREPARE_QUARANTINE_JSON.write_text(
        json.dumps(quarantined, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")

    accounts_prepared = []
    if config.CRM_ACCOUNTS_JSON.exists():
        raw_accounts = json.loads(
            config.CRM_ACCOUNTS_JSON.read_text(encoding="utf-8"))
        accounts_prepared = prepare_accounts(raw_accounts)
        config.ACCOUNTS_PREPARED_JSON.write_text(
            json.dumps(accounts_prepared, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")

    summary = {"input": len(raw_records), "prepared": len(prepared),
               "quarantined": len(quarantined),
               "accounts_prepared": len(accounts_prepared)}
    summary["reconciled"] = (
        summary["input"] == summary["prepared"] + summary["quarantined"])
    print(json.dumps(summary, indent=2))
    return 0 if summary["reconciled"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
