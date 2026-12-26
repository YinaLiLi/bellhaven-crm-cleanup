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


def _by_kind(props, kind):
    return [p for p in props if p["kind"] == kind]


def test_approve_update_fields_lands(mock_crm, tmp_path):
    client, golden, _ = mock_crm
    _, _, props = _build(tmp_path, client)
    prop = _by_kind(props, "update_fields")[0]
    before = client.get_account(prop["account_id"])
    result = apply_proposal(client, prop)
    after = client.get_account(prop["account_id"])
    assert "updated" in result
    for field, (old, new) in prop["changes"].items():
        assert before[field] == old
        assert after[field] == new


def test_approve_create_and_chow_land(mock_crm, tmp_path):
    client, golden, _ = mock_crm
    _, _, props = _build(tmp_path, client)

    create = _by_kind(props, "create")[0]
    result = apply_proposal(client, create)
    created = result["created"]
    assert created["parent_id"] == golden["parent_account_id"]
    assert created["name"] == create["create_fields"]["name"]

    chow = _by_kind(props, "chow")[0]
    old_before = client.get_account(chow["account_id"])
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
    prop = _by_kind(props, "inactivate")[0]
    first = apply_proposal(client, prop)
    second = apply_proposal(client, prop)
    assert "updated" in first
    assert second.get("already_applied") is True


def test_drift_aborts_without_writing(mock_crm, tmp_path):
    client, _, _ = mock_crm
    _, _, props = _build(tmp_path, client)
    prop = _by_kind(props, "update_fields")[0]
    field = next(iter(prop["changes"]))
    # A third value appears between proposal and approval.
    client.update_account(prop["account_id"], {field: "DRIFTED"})
    try:
        apply_proposal(client, prop)
        raise AssertionError("expected DriftError")
    except DriftError:
        pass
    assert client.get_account(prop["account_id"])[field] == "DRIFTED"


def test_http_reject_writes_nothing_and_decision_sticks(
        mock_crm, tmp_path):
    client, _, _ = mock_crm
    paths, _, props = _build(tmp_path, client)
    prop = _by_kind(props, "inactivate")[0]
    before = client.get_account(prop["account_id"])

    app = create_app(client=client,
                     proposals_path=paths["proposals_path"],
                     decisions_path=paths["decisions_path"])
    http = app.test_client()
    resp = http.post(f"/decide/{prop['id']}/rejected")
    assert resp.status_code == 302
    assert client.get_account(prop["account_id"]) == before
    loaded = decisions_mod.load_decisions(paths["decisions_path"])
    assert loaded[prop["id"]]["decision"] == "rejected"

    # Re-running the pipeline never re-proposes a decided item.
    _, summary, props2 = _build(tmp_path, client)
    assert prop["id"] not in {p["id"] for p in props2}
    assert summary["already_decided"] >= 1


def test_http_approve_writes_and_records(mock_crm, tmp_path):
    client, _, _ = mock_crm
    paths, _, props = _build(tmp_path, client)
    prop = _by_kind(props, "update_fields")[0]

    app = create_app(client=client,
                     proposals_path=paths["proposals_path"],
                     decisions_path=paths["decisions_path"])
    http = app.test_client()
    assert http.get("/").status_code == 200
    resp = http.post(f"/decide/{prop['id']}/approved")
    assert resp.status_code == 302
    after = client.get_account(prop["account_id"])
    for field, (_old, new) in prop["changes"].items():
        assert after[field] == new
    loaded = decisions_mod.load_decisions(paths["decisions_path"])
    assert loaded[prop["id"]]["applied"] is True
