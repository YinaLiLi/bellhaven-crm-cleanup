"""Mock CRM: a local stand-in for the Bellhaven CRM sandbox API.

TEST FIXTURE ONLY. This is not the real CRM and holds no real data.
It exists so the client, matcher, review app and evaluations can be
exercised end to end before the real API token is available.

It implements the same endpoints as the real API (per its OpenAPI
spec): GET/POST /api/v1/accounts, GET/PATCH /api/v1/accounts/{id},
GET /api/v1/me, with the same filters and page/page_size pagination.
Any bearer token is accepted - authentication is not what is being
tested here.

The seed holds 120 synthetic accounts built from the real website
locations (data/locations_clean.json), deliberately containing every
case the cleanup must handle:

- exact matches under the Bellhaven parent
- matches whose CRM name is outdated (several flavours)
- matches filed under the WRONG parent - two safe to re-parent
  directly, two protected by the CHOW rule (revenue + AR > 0)
- matches with one stale field (ZIP typo, street number, city)
- duplicate copies of three facilities inside the CRM
- Bellhaven-parent accounts for facilities no longer on the website
- four website locations with no CRM account at all
- other operators' accounts (noise the matcher must ignore)

`build_seed` also returns the golden labels (what the correct answer
is for every seeded case), written to data/mock_golden.json, which
the Step 2 evaluation scores the matcher against.

Run it:
    python tools/mock_crm.py --seed-only     # write DB + golden files
    python tools/mock_crm.py --port 5057     # serve (seeds if needed)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flask import Flask, jsonify, request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.matching.normalize import name_key, street_key  # noqa: E402
from src.scraper import config  # noqa: E402

from src.matching.matcher import PARENT_ACCOUNT_ID
PARENT_ID = PARENT_ACCOUNT_ID
OTHER_PARENTS = ("sunrise-hq", "carefirst-hq")
DB_PATH = config.DATA_DIR / "mock_crm_db.json"
GOLDEN_PATH = config.DATA_DIR / "mock_golden.json"

# Website locations (by index in data/locations_clean.json) assigned
# to each seeded case. Indices are stable because the file is sorted
# by slug.
_CLEAN_IDX = list(range(0, 18))
_DUP_IDX = (1, 5, 9)                 # clean matches with a duplicate copy
_NAME_FIX_IDX = list(range(18, 23))
_WRONG_PARENT_DIRECT_IDX = (23, 24)
_WRONG_PARENT_CHOW_IDX = (25, 26)
_FIELD_FIX_IDX = (27, 28, 29)
_CREATE_IDX = (30, 31, 32, 33)

_CRM_ONLY = [
    ("Bellhaven of Springfield", "1200 Main St", "Springfield", "OH", "45502"),
    ("Bellhaven of Athens", "88 College St", "Athens", "OH", "45701"),
    ("Bellhaven of Findlay", "1800 N Blanchard St", "Findlay", "OH", "45840"),
    ("Bellhaven of Youngstown", "4500 Market St", "Youngstown", "OH", "44512"),
    ("Bellhaven of Elyria", "3200 West River Rd", "Elyria", "OH", "44035"),
]

_FILLER_TOWNS = [
    ("Hudson", "OH", "44236"), ("Lima", "OH", "45801"),
    ("Marion", "OH", "43302"), ("Toledo", "OH", "43623"),
    ("Dayton", "OH", "45406"), ("Akron", "OH", "44313"),
    ("Canton", "OH", "44702"), ("Lorain", "OH", "44052"),
    ("Hamilton", "OH", "45011"), ("Kettering", "OH", "45429"),
    ("Erie", "PA", "16505"), ("Altoona", "PA", "16602"),
    ("Carlisle", "PA", "17015"), ("Monroe", "MI", "48162"),
    ("Kalamazoo", "MI", "49048"), ("Owosso", "MI", "48867"),
    ("Goshen", "IN", "46526"), ("Chesterton", "IN", "46304"),
    ("Columbus", "OH", "43215"), ("Cincinnati", "OH", "45202"),
]
_FILLER_STREETS = ["Elm St", "Oak Ave", "Maple Dr", "Cedar Ln",
                   "River Rd", "Hillcrest Dr", "Park Ave", "Church St",
                   "Sunset Blvd", "Walnut St"]


# The real API's write shape uses billing_* names (the CRM client
# translates on the way out); the mock stores the plain shape, so it
# translates back on the way in.
_WIRE_TO_PLAIN = {
    "billing_street": "street",
    "billing_city": "city",
    "billing_state": "state",
    "billing_zip": "zip",
}


def _plain_fields(fields: dict) -> dict:
    return {_WIRE_TO_PLAIN.get(k, k): v for k, v in fields.items()}


def _account(aid, name, street, city, state, zip5, parent_id,
             revenue=0, ar=0, status="Active", note=""):
    return {
        "id": aid, "name": name, "street": street, "city": city,
        "state": state, "zip": zip5, "parent_id": parent_id,
        "status": status, "note": note,
        "lifetime_revenue": revenue, "outstanding_ar": ar,
        "duplicate_of_account": None, "chow_current_account": None,
    }


def _outdated_name(loc: dict, flavour: int) -> str:
    name = loc["name"]
    if flavour == 0:
        return f"{name} LLC"
    if flavour == 1:
        return name.replace("Bellhaven", "Bell Haven")
    if flavour == 2:
        return f"{loc['city']} Senior Living"          # pre-rebrand name
    if flavour == 3:
        return f"{loc['city']} Bellhaven"              # word order swapped
    return f"{name} Senior Living"


def _field_fix(loc: dict, flavour: int) -> dict:
    """Return (street, city, zip) with exactly one field gone stale."""
    street, city, zip5 = loc["street"], loc["city"], loc["zip"]
    if flavour == 0:                                    # ZIP typo
        zip5 = zip5[:-1] + str((int(zip5[-1]) + 1) % 10)
    elif flavour == 1:                                  # street number off
        num, _, rest = street.partition(" ")
        street = f"{int(num) + 2} {rest}"
    else:                                               # city misspelled
        city = city[:-2] + city[-1] + city[-2]
    return {"street": street, "city": city, "zip": zip5}


def build_seed(locations: list[dict]) -> tuple[list[dict], dict, list[dict]]:
    """Build the synthetic accounts, golden labels, and contacts.

    Every location-representative account gets one Administrator
    contact carrying the website's administrator name, so the
    contact reconciliation agrees across the whole mock seed and
    produces no contact proposals; the contact write paths are
    exercised by unit tests with hand-built proposals instead.
    """
    assert len(locations) == 34, "seed is designed for the 34 locations"
    accounts: list[dict] = []
    contacts: list[dict] = []
    golden: dict = {"parent_account_id": PARENT_ID, "locations": {},
                    "duplicates": [], "crm_only": [], "other_accounts": []}
    counter = [0]

    def next_id() -> str:
        counter[0] += 1
        return f"acct-{counter[0]:04d}"

    accounts.append(_account(PARENT_ID, "Bellhaven Senior Living",
                             "400 Bellhaven Way", "Columbus", "OH",
                             "43215", None))
    for pid, pname in (("sunrise-hq", "Sunrise Senior Living"),
                       ("carefirst-hq", "CareFirst Communities")):
        accounts.append(_account(pid, pname, "1 Corporate Plaza",
                                 "Columbus", "OH", "43215", None))
        golden["other_accounts"].append(pid)

    def primary(loc, **overrides):
        acct = _account(next_id(), loc["name"], loc["street"],
                        loc["city"], loc["state"], loc["zip"], PARENT_ID)
        acct.update(overrides)
        accounts.append(acct)
        contacts.append({
            "contact_id": f"ct-{len(contacts) + 1:04d}",
            "account_id": acct["id"],
            "name": loc.get("administrator") or "",
            "title": "Administrator", "email": "", "phone": "",
            "is_active": True})
        return acct

    for i in _CLEAN_IDX:
        loc = locations[i]
        acct = primary(loc, lifetime_revenue=20000 + 1000 * i,
                       outstanding_ar=100 * i)
        golden["locations"][loc["slug"]] = {
            "class": "clean", "account_id": acct["id"], "fix_kinds": []}
        if i in _DUP_IDX:
            copy = primary(loc, name=f"{loc['name']} (old record)",
                           lifetime_revenue=0, outstanding_ar=0)
            golden["duplicates"].append(
                {"slug": loc["slug"], "survivor": acct["id"],
                 "loser": copy["id"]})

    for n, i in enumerate(_NAME_FIX_IDX):
        loc = locations[i]
        acct = primary(loc, name=_outdated_name(loc, n),
                       lifetime_revenue=15000, outstanding_ar=200)
        golden["locations"][loc["slug"]] = {
            "class": "fix", "account_id": acct["id"],
            "fix_kinds": ["name"]}

    for i in _WRONG_PARENT_DIRECT_IDX:
        loc = locations[i]
        revenue, ar = (0, 0) if i == 23 else (45000, 0)
        acct = primary(loc, parent_id=OTHER_PARENTS[0],
                       lifetime_revenue=revenue, outstanding_ar=ar)
        golden["locations"][loc["slug"]] = {
            "class": "fix", "account_id": acct["id"],
            "fix_kinds": ["parent"]}

    for i in _WRONG_PARENT_CHOW_IDX:
        loc = locations[i]
        revenue, ar = (120000, 3400) if i == 25 else (8000, 250)
        acct = primary(loc, parent_id=OTHER_PARENTS[0],
                       lifetime_revenue=revenue, outstanding_ar=ar)
        golden["locations"][loc["slug"]] = {
            "class": "fix", "account_id": acct["id"],
            "fix_kinds": ["parent_chow"]}

    for n, i in enumerate(_FIELD_FIX_IDX):
        loc = locations[i]
        acct = primary(loc, lifetime_revenue=9000, outstanding_ar=0,
                       **_field_fix(loc, n))
        golden["locations"][loc["slug"]] = {
            "class": "fix", "account_id": acct["id"],
            "fix_kinds": ["fields"]}

    for i in _CREATE_IDX:
        golden["locations"][locations[i]["slug"]] = {
            "class": "create", "account_id": None, "fix_kinds": []}

    for name, street, city, state, zip5 in _CRM_ONLY:
        acct = _account(next_id(), name, street, city, state, zip5,
                        PARENT_ID, revenue=30000, ar=0)
        accounts.append(acct)
        golden["crm_only"].append(acct["id"])

    # Other operators' facilities: noise the matcher must ignore.
    loc_addr_keys = {(street_key(l["street"]), l["zip"]) for l in locations}
    loc_name_keys = {(name_key(l["name"]), l["zip"]) for l in locations}
    n = 0
    while len(accounts) < 120:
        town, state, zip5 = _FILLER_TOWNS[n % len(_FILLER_TOWNS)]
        street_name = _FILLER_STREETS[(n // len(_FILLER_TOWNS))
                                      % len(_FILLER_STREETS)]
        street = f"{100 + 137 * n} {street_name}"
        brand = "Sunrise" if n % 2 == 0 else "CareFirst"
        name = f"{brand} of {town}" if n % 3 else f"{town} Senior Residence"
        n += 1
        if (street_key(street), zip5) in loc_addr_keys:
            continue
        if (name_key(name), zip5) in loc_name_keys:
            continue
        acct = _account(next_id(), name, street, town, state, zip5,
                        OTHER_PARENTS[n % 2], revenue=5000 * (n % 5),
                        ar=50 * (n % 3))
        accounts.append(acct)
        golden["other_accounts"].append(acct["id"])

    return accounts, golden, contacts


# ---------------------------------------------------------------------

class _Store:
    """Account store, optionally persisted to a JSON file.

    Contacts live in memory only (the persisted file keeps its
    accounts-only shape); a freshly seeded app always has them.
    """

    def __init__(self, accounts: list[dict], db_path: Path | None,
                 contacts: list[dict] | None = None):
        self.db_path = db_path
        self.accounts = {a["id"]: dict(a) for a in accounts}
        self.contacts = {c["contact_id"]: dict(c)
                         for c in contacts or []}
        self.seq = 0
        self.contact_seq = 0

    @classmethod
    def load(cls, db_path: Path) -> "_Store":
        data = json.loads(db_path.read_text(encoding="utf-8"))
        return cls(data, db_path)

    def save(self):
        if self.db_path:
            self.db_path.write_text(
                json.dumps(list(self.accounts.values()), indent=2,
                           sort_keys=True) + "\n", encoding="utf-8")

    def create(self, fields: dict) -> dict:
        self.seq += 1
        acct = _plain_fields(fields)
        acct.setdefault("id", f"mock-{self.seq:04d}")
        while acct["id"] in self.accounts:
            self.seq += 1
            acct["id"] = f"mock-{self.seq:04d}"
        self.accounts[acct["id"]] = acct
        self.save()
        return acct


def create_app(accounts: list[dict] | None = None,
               contacts: list[dict] | None = None,
               db_path: Path | None = None) -> Flask:
    if db_path is not None and db_path.exists():
        store = _Store.load(db_path)
    else:
        if accounts is None:
            locations = json.loads(
                config.PREPARED_JSON.read_text(encoding="utf-8"))
            accounts, _, contacts = build_seed(locations)
        store = _Store(accounts, db_path, contacts)
        store.save()

    app = Flask(__name__)

    @app.get("/api/v1/me")
    def me():
        return jsonify({"id": "mock-user", "name": "Mock Reviewer",
                        "email": "mock@example.test"})

    @app.get("/api/v1/accounts")
    def list_accounts():
        args = request.args
        items = list(store.accounts.values())
        q = (args.get("q") or "").lower()
        if q:
            items = [a for a in items
                     if q in " ".join(str(a.get(k) or "") for k in
                                      ("name", "street", "city")).lower()]
        for key in ("city", "state", "zip", "street", "parent_id"):
            want = args.get(key)
            if want:
                items = [a for a in items
                         if str(a.get(key) or "") == want]
        items.sort(key=lambda a: str(a["id"]))
        page = int(args.get("page", 1))
        page_size = int(args.get("page_size", 50))
        start = (page - 1) * page_size
        return jsonify({"items": items[start:start + page_size],
                        "total": len(items), "page": page,
                        "page_size": page_size})

    @app.get("/api/v1/accounts/<account_id>")
    def get_account(account_id):
        acct = store.accounts.get(account_id)
        if acct is None:
            return jsonify({"detail": "account not found"}), 404
        return jsonify(acct)

    @app.post("/api/v1/accounts")
    def create_account():
        acct = store.create(request.get_json(force=True))
        return jsonify(acct), 201

    @app.patch("/api/v1/accounts/<account_id>")
    def update_account(account_id):
        acct = store.accounts.get(account_id)
        if acct is None:
            return jsonify({"detail": "account not found"}), 404
        acct.update(_plain_fields(request.get_json(force=True)))
        store.save()
        return jsonify(acct)

    @app.get("/api/v1/contacts")
    def list_contacts():
        args = request.args
        items = list(store.contacts.values())
        want = args.get("account_id")
        if want:
            items = [c for c in items if c.get("account_id") == want]
        items.sort(key=lambda c: str(c["contact_id"]))
        page = int(args.get("page", 1))
        page_size = int(args.get("page_size", 50))
        start = (page - 1) * page_size
        return jsonify({"items": items[start:start + page_size],
                        "total": len(items), "page": page,
                        "page_size": page_size})

    @app.get("/api/v1/contacts/<contact_id>")
    def get_contact(contact_id):
        contact = store.contacts.get(contact_id)
        if contact is None:
            return jsonify({"detail": "contact not found"}), 404
        return jsonify(contact)

    @app.post("/api/v1/contacts")
    def create_contact():
        store.contact_seq += 1
        contact = dict(request.get_json(force=True))
        contact.setdefault("contact_id",
                           f"mock-ct-{store.contact_seq:04d}")
        while contact["contact_id"] in store.contacts:
            store.contact_seq += 1
            contact["contact_id"] = f"mock-ct-{store.contact_seq:04d}"
        store.contacts[contact["contact_id"]] = contact
        return jsonify(contact), 201

    @app.patch("/api/v1/contacts/<contact_id>")
    def update_contact(contact_id):
        contact = store.contacts.get(contact_id)
        if contact is None:
            return jsonify({"detail": "contact not found"}), 404
        contact.update(request.get_json(force=True))
        return jsonify(contact)

    return app


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5057)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--golden", type=Path, default=GOLDEN_PATH)
    parser.add_argument("--seed-only", action="store_true",
                        help="write the DB + golden files and exit")
    args = parser.parse_args()

    locations = json.loads(config.PREPARED_JSON.read_text(encoding="utf-8"))
    accounts, golden, _contacts = build_seed(locations)
    args.db.write_text(json.dumps(accounts, indent=2, sort_keys=True) + "\n",
                       encoding="utf-8")
    args.golden.write_text(
        json.dumps(golden, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    print(json.dumps({"seeded_accounts": len(accounts),
                      "db": str(args.db), "golden": str(args.golden)}))
    if args.seed_only:
        return 0
    create_app(db_path=args.db).run(host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
