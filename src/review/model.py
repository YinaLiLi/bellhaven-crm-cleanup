"""Build the review app's store model from pipeline outputs.

One entry per store (website community or CRM-only account), with
the CRM card in the CRM's own layout, its contacts, and its review
items (proposals, plus a confirm item for a clean match). The review
app renders this model; the shape mirrors the demo page exactly.
"""

from __future__ import annotations


def build_stores(proposals, classified, raw_accounts, raw_locations,
                 contacts, bell_parent_id):
    """Return the sorted list of store dicts for the review UI."""
    # Snapshot records arrive in the API's wire shape (account_id,
    # billing_*) from a raw pull, or in the client's plain shape
    # (id, street, ...) after a refresh through CRMClient. Accept
    # both: the account key and address fields are read tolerantly.
    def _key(a):
        return a.get("account_id") or a.get("id")

    raw_by_id = {_key(a): a for a in raw_accounts}
    name_by_id = {_key(a): a.get("name", "") for a in raw_accounts}
    contacts_by_acct: dict = {}
    for _c in contacts or []:
        contacts_by_acct.setdefault(_c["account_id"], []).append(_c)
    loc_by_slug = {l["slug"]: l for l in raw_locations}
    loc_slug_by_acct = {
        c["account"]["id"]: c["location"]["slug"]
        for c in classified
        if c.get("account") and c.get("location")}
    BELL_PARENT = bell_parent_id
    props = proposals

    def money(v):
        return "$" + format(int(v or 0), ",")


    def crm_card(raw, loc_raw):
        """The 12 CRM fields, display-ready."""
        if raw:
            return {
                "id": _key(raw),
                "parent": raw.get("parent_name") or name_by_id.get(raw.get("parent_id"), ""),
                "status": raw.get("status", ""),
                "care": raw.get("care_type", ""),
                "phone": raw.get("phone", ""),
                "street": raw.get("billing_street") or raw.get("street", ""),
                "cityline": f"{raw.get('billing_city') or raw.get('city', '')}, {raw.get('billing_state') or raw.get('state', '')} {raw.get('billing_zip') or raw.get('zip', '')}",
                "revenue": money(raw.get("lifetime_revenue")),
                "ar": money(raw.get("outstanding_ar")),
                "chow": raw.get("chow_current_account") or "",
                "dupof": raw.get("duplicate_of_account") or "",
                "note": raw.get("note") or "",
                "updated": raw.get("updated_at", ""),
            }
        # Website-only store, mapped into the CRM card format.
        addr = (loc_raw.get("address") or "").split("\n")
        cityline = addr[1] if len(addr) > 1 else ""
        return {
            "id": "",
            "parent": name_by_id.get(BELL_PARENT, ""),
            "status": "Active",
            "care": ", ".join(loc_raw.get("care_offerings") or []),
            "phone": loc_raw.get("phone", ""),
            "street": addr[0] if addr else "",
            "cityline": cityline,
            "revenue": "", "ar": "", "chow": "", "dupof": "",
            "note": "", "updated": "",
        }


    stores = {}


    def get_store(key, tag, display_name, loc, acct, raw, loc_raw):
        if key not in stores:
            stores[key] = {
                "key": key, "tag": tag, "display_name": display_name,
                "city": (loc or acct or {}).get("city", ""),
                "state": (loc or acct or {}).get("state", ""),
                "source_url": (loc_raw or {}).get("source_url"),
                "card": crm_card(raw, loc_raw),
                "contacts": contacts_by_acct.get(_key(raw), []) if raw else [],
                "items": [],
                "search": " ".join([
                    display_name, (loc or {}).get("name", ""),
                    (acct or {}).get("name", ""),
                    (loc or acct or {}).get("city", ""),
                    (loc or acct or {}).get("state", ""),
                    (loc or acct or {}).get("street", ""),
                    (loc or acct or {}).get("zip", ""),
                ]).lower(),
            }
        return stores[key]



    def changes_of(p, loc):
        """Card-cell key -> new display value, for the red boxes."""
        out = {}
        create_name = next((a["fields"].get("name") for a in p["actions"]
                            if a["op"] == "create"), None)
        for a in p["actions"]:
            if a["op"] != "update":
                continue
            cityline_done = False
            for f, (_old, new) in a["set"].items():
                if f == "name":
                    out["title"] = new
                elif f == "parent_id":
                    out["parent"] = name_by_id.get(new, new)
                elif f == "street":
                    out["street"] = new
                elif f in ("city", "state", "zip") and not cityline_done:
                    out["cityline"] = f"{loc['city']}, {loc['state']} {loc['zip']}"
                    cityline_done = True
                elif f == "status":
                    out["status"] = new
                elif f == "care_type":
                    out["care"] = new
                elif f == "phone":
                    out["phone"] = new
                elif f == "duplicate_of_account":
                    out["dupof"] = f"{name_by_id.get(new, new)} ({new})"
                elif f == "note":
                    out["note"] = new
                elif f == "chow_current_account":
                    out["chow"] = create_name or new
        return out


    for p in props:
        m = p["match"]
        loc, acct = m.get("location"), m.get("account")
        prob = p["problem"]
        if p["actions"] and all(a["op"] in ("create_contact", "update_contact")
               for a in p["actions"]):
            raw = raw_by_id[m["account_id"]]
            loc_raw = loc_by_slug.get(loc["slug"]) if loc else None
            st = get_store("acct-" + m["account_id"], "issues", acct["name"],
                           loc, acct, raw, loc_raw)
            create = next((a for a in p["actions"]
                           if a["op"] == "create_contact"), None)
            retire = next((a for a in p["actions"]
                           if a["op"] == "update_contact"), None)
            if retire:
                old_name = (m.get("contact") or {}).get("name", "")
                st["items"].append({
                    "id": p["id"], "title": "Replace Administrator contact",
                    "changes": {}, "contact": True,
                    "contact_new": create["fields"]["name"],
                    "contact_old": old_name,
                    "notes": ""})
            else:
                st["items"].append({
                    "id": p["id"], "title": "Add Administrator contact",
                    "changes": {}, "contact": True,
                    "contact_new": create["fields"]["name"],
                    "notes": ""})
            continue
        if prob == "needs_fix":
            raw = raw_by_id[m["account_id"]]
            loc_raw = loc_by_slug.get(loc["slug"]) if loc else None
            st = get_store("acct-" + m["account_id"], "issues", acct["name"],
                           loc, acct, raw, loc_raw)
            is_chow = any(a["op"] == "create" for a in p["actions"])
            changes = changes_of(p, loc)
            _LBL = {"name": "name", "street": "street", "city": "city",
                    "state": "state", "zip": "ZIP", "parent_id": "parent",
                    "care_type": "care type", "phone": "phone", "status": "status"}
            _fields = []
            for a in p["actions"]:
                if a["op"] == "update":
                    for f in a["set"]:
                        if _LBL.get(f) and _LBL[f] not in _fields:
                            _fields.append(_LBL[f])
            title = "Fix " + ", ".join(_fields)
            if _fields == ["status"] and any(
                    a["op"] == "update"
                    and a["set"].get("status", [None, None])[1] == "Active"
                    for a in p["actions"]):
                title = "Set status to Active"
            item = {"id": p["id"], "title": title, "changes": changes,
                    "notes": " ".join(p.get("rule_notes") or [])}
            if is_chow:
                item["title"] = "Fix parent (CHOW)"
                cf = next(a["fields"] for a in p["actions"]
                          if a["op"] == "create")
                item["changes"] = {"chow": cf.get("name", "")}
                cc = next((a for a in p["actions"]
                           if a["op"] == "create_contact"), None)
                item["chow_card"] = {
                "note": cf.get("note", ""),
                    "contact": cc["fields"]["name"] if cc else "",
                    "name": cf.get("name", ""),
                    "parent": name_by_id.get(cf.get("parent_id"),
                                             cf.get("parent_id") or ""),
                    "care": cf.get("care_type", ""),
                    "phone": cf.get("phone", ""),
                    "street": cf.get("street", ""),
                    "cityline": f"{cf.get('city', '')}, {cf.get('state', '')} "
                                f"{cf.get('zip', '')}"}
            st["items"].append(item)
        elif prob == "missing_in_crm":
            loc_raw = loc_by_slug[loc["slug"]]
            st = get_store("loc-" + loc["slug"], "new", loc["name"],
                           loc, None, None, loc_raw)
            st["items"].append({"id": p["id"],
                                "title": "Create this account in the CRM",
                                "changes": {}, "notes": ""})
            _cf = next((a["fields"] for a in p["actions"]
                        if a["op"] == "create"), {})
            if _cf.get("note"):
                st["card"]["note"] = _cf["note"]
        elif prob == "not_on_website":
            raw = raw_by_id[m["account_id"]]
            st = get_store("acct-" + m["account_id"], "inactive", acct["name"],
                           None, acct, raw, None)
            st["items"].append({"id": p["id"],
                                "title": "Not on the website - set status to Inactive",
                                "changes": changes_of(p, None), "notes": ""})
        elif prob == "duplicate":
            raw = raw_by_id[m["account_id"]]
            st = get_store("dup-" + m["account_id"], "duplicate", acct["name"],
                           None, acct, raw, None)
            surv = name_by_id.get(m.get("survivor_id"), m.get("survivor_id"))
            st["survivor_id"] = m.get("survivor_id")
            st["items"].append({"id": p["id"],
                                "title": f"Duplicate of {surv} ({m.get('survivor_id')}) - mark as duplicate and set Inactive",
                                "changes": changes_of(p, None),
                                "notes": ""})
            # The other copy is shown on the same page as a second
            # card, with its own choice: keep THAT version instead
            # and mark this page's account as the duplicate. The
            # flip item carries no changes of its own - its buttons
            # live on the pair card - and the server builds the
            # flipped proposal if it is approved.
            surv_raw = raw_by_id.get(m.get("survivor_id"))
            if surv_raw:
                st["pair_card"] = crm_card(surv_raw, None)
                st["pair_name"] = surv_raw.get("name", "")
                st["pair_contacts"] = contacts_by_acct.get(
                    m.get("survivor_id"), [])
                st["items"].append({
                    "id": p["id"] + ":flip",
                    "title": f"Duplicate of {acct['name']} ({m['account_id']}) - mark as duplicate and set Inactive",
                    "changes": {}, "notes": "", "flip": True})
            # The website record for this facility, so the reviewer
            # can see which copy actually agrees with it (the two
            # copies can differ - phone, administrator - and the
            # page must show the reference, not just the copies).
            slug = loc_slug_by_acct.get(m.get("survivor_id"))
            wloc = loc_by_slug.get(slug) if slug else None
            if wloc:
                st["source_url"] = wloc.get("source_url")
                addr = (wloc.get("address") or "").split("\n")
                st["web"] = {
                    "name": wloc.get("name", ""),
                    "phone": wloc.get("phone", ""),
                    "street": addr[0] if addr else "",
                    "cityline": addr[1] if len(addr) > 1 else "",
                    "admin": wloc.get("administrator", ""),
                }
        elif prob == "needs_review":
            raw = raw_by_id[m["account_id"]]
            loc_raw = loc_by_slug.get(loc["slug"]) if loc else None
            st = get_store("acct-" + m["account_id"], "issues", acct["name"],
                           loc, acct, raw, loc_raw)
            st["items"].append({"id": p["id"],
                                "title": "Needs manual review",
                                "changes": {},
                                "notes": " ".join(p.get("rule_notes") or [])})

    for c in classified:
        if c["class"] != "matched_clean":
            continue
        if c.get("dup_partner"):
            # The surviving half of a duplicate pair gets no
            # separate store and no confirm item: choosing that
            # version on the duplicate page IS the confirmation.
            continue
        loc, acct = c["location"], c["account"]
        raw = raw_by_id[acct["id"]]
        loc_raw = loc_by_slug.get(loc["slug"])
        st = get_store("acct-" + acct["id"], "match", acct["name"],
                       loc, acct, raw, loc_raw)
        st["items"].append({"id": "match-" + acct["id"],
                            "title": "Confirm this match", "changes": {},
                            "notes": ""})

    for _st in stores.values():
        if _st["tag"] == "match" and any(
                not i["id"].startswith("match-") for i in _st["items"]):
            _st["tag"] = "issues"

    # an issues store is not a clean match: no separate confirm item -
    # approving its fixes is the confirmation
    for _st in stores.values():
        _surv = stores.get("acct-" + str(_st.get("survivor_id")))
        if _st["tag"] == "duplicate" and _surv and _surv.get("source_url"):
            _st["source_url"] = _surv["source_url"]

    for _st in stores.values():
        if _st["tag"] == "issues":
            _st["items"] = [i for i in _st["items"]
                            if not i["id"].startswith("match-")]

    # A facility whose only CRM account is Inactive is, for the
    # reviewer, a new site: the store is live on the website and not
    # live in the CRM. It is grouped with the New site stores, not
    # with the ordinary fix-ups.
    for _st in stores.values():
        if any(i["title"] == "Set status to Active"
               for i in _st["items"]):
            _st["tag"] = "new"

    # Duplicate overlap: duplicate is the one classification that
    # can coincide with another. Fix proposals tagged dup_link were
    # built into the two copies' own stores above; move those items
    # onto the duplicate page, marked with the copy they belong to,
    # so the page can show each version's fixes under its own card
    # once that version is selected. A store emptied by the move
    # was only a routing shell and disappears.
    move_map = {}
    for p in props:
        if p.get("dup_link"):
            move_map[p["id"]] = (p["dup_link"], p.get("for_account"))
    if move_map:
        for _st in list(stores.values()):
            keep = []
            for i in _st["items"]:
                mv = move_map.get(i["id"])
                if mv and mv[0] in stores and mv[0] != _st["key"]:
                    i["for_account"] = mv[1]
                    stores[mv[0]]["items"].append(i)
                else:
                    keep.append(i)
            _st["items"] = keep
        for key in [k for k, s in stores.items() if not s["items"]]:
            del stores[key]

    return sorted(stores.values(),
                    key=lambda s: ({"issues": 0, "new": 1, "inactive": 2,
                                    "duplicate": 3, "match": 4}[s["tag"]],
                                   s["display_name"]))
