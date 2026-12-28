"""Tests for review + write-back, against the live mock CRM.

Covers the Step 3 behaviours: an approval lands exactly the
proposed change, a rejection writes nothing, a decided proposal is
never re-proposed, a drifted account aborts the apply, and applying
twice writes once.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import pipeline  # noqa: E402
from src.crm.snapshot import refresh_snapshot  # noqa: E402
from src.review.app import DriftError, apply_proposal, create_app  # noqa: E402
from src.state import decisions as decisions_mod  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _build(tmp_path, client):
    """Snapshot the mock CRM and build proposals into tmp files."""
    paths = {
        "locations_path": ROOT / "data" / "locations_clean.json",
        "snapshot_path": tmp_path / "crm_accounts.json",
        "decisions_path": tmp_path / "decisions.json",
        "proposals_path": tmp_path / "proposals.json",
    }
    # build_proposals wants raw locations; locations_clean rows carry
    # address_raw, so feed the raw scraper output instead.
    paths["locations_path"] = ROOT / "data" / "locations.json"
    refresh_snapshot(client, paths["snapshot_path"])
    summary = pipeline.build_proposals(**paths)
    props = json.loads(paths["proposals_path"].read_text(encoding="utf-8"))
    return paths, summary, props


def _by_problem(props, tag):
    return [p for p in props if p["problem"] == tag]


def _field_fix(props):
    return [p for p in _by_problem(props, "needs_fix")
            if not any(a["op"] == "create" for a in p["actions"])
            and "parent_id" not in _update_set(p)]


def _chow(props):
    return next(p for p in _by_problem(props, "needs_fix")
                if any(a["op"] == "create" for a in p["actions"]))


def _update_set(p):
    merged = {}
    for a in p["actions"]:
        if a["op"] == "update":
            merged.update(a["set"])
    return merged


def _create_fields(p):
    for a in p["actions"]:
        if a["op"] == "create":
            return a["fields"]
    return {}


def _account_id(p):
    return p["match"]["account_id"]


def test_approve_update_fields_lands(mock_crm, tmp_path):
    client, golden, _ = mock_crm
    _, _, props = _build(tmp_path, client)
    prop = _field_fix(props)[0]
    before = client.get_account(_account_id(prop))
    result = apply_proposal(client, prop)
    after = client.get_account(_account_id(prop))
    assert "updated" in result
    for field, (old, new) in _update_set(prop).items():
        assert before[field] == old
        assert after[field] == new


def test_approve_create_and_chow_land(mock_crm, tmp_path):
    client, golden, _ = mock_crm
    _, _, props = _build(tmp_path, client)

    create = _by_problem(props, "missing_in_crm")[0]
    result = apply_proposal(client, create)
    created = result["created"]
    assert created["parent_id"] == golden["parent_account_id"]
    assert created["name"] == _create_fields(create)["name"]

    chow = _chow(props)
    old_before = client.get_account(_account_id(chow))
    result = apply_proposal(client, chow)
    new_acct, old_after = result["created"], result["patched"]
    # New account under the correct parent, carrying the facility.
    assert new_acct["parent_id"] == golden["parent_account_id"]
    assert new_acct["name"] == old_before["name"]
    # Old account preserved: parent and billing untouched, link set.
    assert old_after["parent_id"] == old_before["parent_id"]
    assert old_after["lifetime_revenue"] == old_before["lifetime_revenue"]
    assert old_after["outstanding_ar"] == old_before["outstanding_ar"]
    assert old_after["chow_current_account"] == new_acct["id"]


def test_double_apply_writes_once(mock_crm, tmp_path):
    client, _, _ = mock_crm
    _, _, props = _build(tmp_path, client)
    prop = _by_problem(props, "not_on_website")[0]
    first = apply_proposal(client, prop)
    second = apply_proposal(client, prop)
    assert "updated" in first
    assert second.get("already_applied") is True


def test_drift_aborts_without_writing(mock_crm, tmp_path):
    client, _, _ = mock_crm
    _, _, props = _build(tmp_path, client)
    prop = _field_fix(props)[0]
    field = next(iter(_update_set(prop)))
    # A third value appears between proposal and approval.
    client.update_account(_account_id(prop), {field: "DRIFTED"})
    try:
        apply_proposal(client, prop)
        raise AssertionError("expected DriftError")
    except DriftError:
        pass
    assert client.get_account(_account_id(prop))[field] == "DRIFTED"


def test_http_reject_writes_nothing_and_decision_sticks(
        mock_crm, tmp_path):
    client, _, _ = mock_crm
    paths, _, props = _build(tmp_path, client)
    prop = _by_problem(props, "not_on_website")[0]
    before = client.get_account(_account_id(prop))

    app = create_app(client=client,
                     proposals_path=paths["proposals_path"],
                     decisions_path=paths["decisions_path"])
    http = app.test_client()
    resp = http.post(f"/decide/{prop['id']}/rejected")
    assert resp.status_code == 302
    assert client.get_account(_account_id(prop)) == before
    loaded = decisions_mod.load_decisions(paths["decisions_path"])
    assert loaded[prop["id"]]["decision"] == "rejected"

    # Re-running the pipeline never re-proposes a decided item.
    _, summary, props2 = _build(tmp_path, client)
    assert prop["id"] not in {p["id"] for p in props2}
    assert summary["already_decided"] >= 1


def test_http_approve_writes_and_records(mock_crm, tmp_path):
    client, _, _ = mock_crm
    paths, _, props = _build(tmp_path, client)
    prop = _field_fix(props)[0]

    app = create_app(client=client,
                     proposals_path=paths["proposals_path"],
                     decisions_path=paths["decisions_path"])
    http = app.test_client()
    assert http.get("/").status_code == 200
    resp = http.post(f"/decide/{prop['id']}/approved")
    assert resp.status_code == 302
    after = client.get_account(_account_id(prop))
    for field, (_old, new) in _update_set(prop).items():
        assert after[field] == new
    loaded = decisions_mod.load_decisions(paths["decisions_path"])
    assert loaded[prop["id"]]["applied"] is True


def test_apply_contact_update_and_create(mock_crm):
    client, golden, _ = mock_crm
    target = client.list_contacts()[0]
    replace = {
        "id": "contact-replace", "problem": "needs_fix",
        "match": {"account_id": target["account_id"]},
        "actions": [
            {"op": "update_contact",
             "contact_id": target["contact_id"],
             "set": {"is_active": [True, False]}},
            {"op": "create_contact", "fields": {
                "account_id": target["account_id"], "name": "New Name",
                "title": "Administrator", "email": "", "phone": "",
                "is_active": True}}],
        "rule_notes": []}
    apply_proposal(client, replace)
    assert client.get_contact(target["contact_id"])["is_active"] is False
    apply_proposal(client, replace)  # idempotent: still one New Name
    made = [c for c in client.list_contacts(
        account_id=target["account_id"]) if c["name"] == "New Name"]
    assert len(made) == 1

    create = {
        "id": "contact-create", "problem": "needs_fix",
        "match": {"account_id": "sunrise-hq"},
        "actions": [{"op": "create_contact", "fields": {
            "account_id": "sunrise-hq", "name": "Ada Admin",
            "title": "Administrator", "email": "", "phone": "",
            "is_active": True}}],
        "rule_notes": []}
    apply_proposal(client, create)
    apply_proposal(client, create)  # idempotent: still exactly one
    made = [c for c in client.list_contacts(account_id="sunrise-hq")
            if c["name"] == "Ada Admin"]
    assert len(made) == 1


def test_chow_apply_creates_the_contact_on_the_new_account(mock_crm):
    client, _golden, _accounts = mock_crm
    accounts = client.list_accounts()
    old = next(a for a in accounts if a.get("lifetime_revenue"))
    new_fields = {
        "name": "Brand New Facility", "street": "1 New Way",
        "city": "Nowhere", "state": "OH", "zip": "44000",
        "parent_id": old["parent_id"], "status": "Active",
        "lifetime_revenue": 0, "outstanding_ar": 0}
    proposal = {
        "id": "chow-with-contact", "problem": "needs_fix",
        "match": {"account_id": old["id"],
                  "account": {"parent_id": old["parent_id"]}},
        "actions": [
            {"op": "create", "fields": new_fields},
            {"op": "update", "account_id": old["id"],
             "set": {"chow_current_account": [
                 old.get("chow_current_account"), "$created"]}},
            {"op": "create_contact", "fields": {
                "account_id": "$created", "name": "New Admin",
                "title": "Administrator", "email": "", "phone": "",
                "is_active": True}}],
        "rule_notes": []}
    apply_proposal(client, proposal)
    created = next(a for a in client.list_accounts()
                   if a["name"] == "Brand New Facility")
    contacts = client.list_contacts(account_id=created["id"])
    assert [c["name"] for c in contacts] == ["New Admin"]
    apply_proposal(client, proposal)  # idempotent: still one contact
    contacts = client.list_contacts(account_id=created["id"])
    assert len(contacts) == 1


def test_create_does_not_reuse_inactive_account(mock_crm, tmp_path):
    """Regression (review 2.2): the already-created check must only
    reuse an Active account. An Inactive namesake - e.g. a leftover
    a reset inactivated - is not the store the website lists."""
    client, _, _ = mock_crm
    _, _, props = _build(tmp_path, client)
    create = _by_problem(props, "missing_in_crm")[0]
    first = apply_proposal(client, create)["created"]
    client.update_account(first["id"], {"status": "Inactive"})
    second = apply_proposal(client, create)["created"]
    assert second["id"] != first["id"]
    assert second["status"] == "Active"
    # The Active account is reused from here on: no third copy.
    third = apply_proposal(client, create)
    assert third.get("already_applied") is True


def test_chow_retry_completes_contact_after_partial_run(mock_crm):
    """Regression (review 2.3): if a first CHOW run created the
    replacement and set the link but died before the contact step,
    re-approving must finish the remaining actions instead of
    returning already_applied at the link check."""
    client, _golden, _accounts = mock_crm
    accounts = client.list_accounts()
    old = next(a for a in accounts if a.get("lifetime_revenue"))
    new_fields = {
        "name": "Brand New Facility", "street": "1 New Way",
        "city": "Nowhere", "state": "OH", "zip": "44000",
        "parent_id": old["parent_id"], "status": "Active",
        "lifetime_revenue": 0, "outstanding_ar": 0}
    proposal = {
        "id": "chow-partial-retry", "problem": "needs_fix",
        "match": {"account_id": old["id"],
                  "account": {"parent_id": old["parent_id"]}},
        "actions": [
            {"op": "create", "fields": new_fields},
            {"op": "update", "account_id": old["id"],
             "set": {"chow_current_account": [
                 old.get("chow_current_account"), "$created"]}},
            {"op": "create_contact", "fields": {
                "account_id": "$created", "name": "New Admin",
                "title": "Administrator", "email": "", "phone": "",
                "is_active": True}}],
        "rule_notes": []}
    # The partial state: replacement created, link set, no contact.
    created = client.create_account(new_fields)
    client.update_account(old["id"],
                          {"chow_current_account": created["id"]})
    apply_proposal(client, proposal)
    contacts = client.list_contacts(account_id=created["id"])
    assert [c["name"] for c in contacts] == ["New Admin"]
    same_name = [a for a in client.list_accounts()
                 if a["name"] == "Brand New Facility"]
    assert len(same_name) == 1
