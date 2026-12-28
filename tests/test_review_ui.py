"""The new review UI: page load, JSON decisions, match confirms,
and the one-click reset, against the live mock CRM."""

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import pipeline  # noqa: E402
from src.crm.snapshot import refresh_snapshot  # noqa: E402
from src.review.app import create_app  # noqa: E402
from src.state import decisions as decisions_mod  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _setup(mock_crm, tmp_path):
    client, _golden, _accounts = mock_crm
    paths = {
        "locations_path": ROOT / "data" / "locations.json",
        "snapshot_path": tmp_path / "crm_accounts.json",
        "decisions_path": tmp_path / "decisions.json",
        "proposals_path": tmp_path / "proposals.json",
    }
    refresh_snapshot(client, paths["snapshot_path"])
    # the pristine snapshot doubles as the reset baseline
    originals = tmp_path / "originals"
    originals.mkdir()
    shutil.copy(paths["snapshot_path"],
                originals / "crm_accounts_original.json")
    shutil.copy(tmp_path / "crm_contacts.json",
                originals / "crm_contacts_original.json")
    pipeline.build_proposals(**paths)
    app = create_app(client=client,
                     proposals_path=paths["proposals_path"],
                     decisions_path=paths["decisions_path"],
                     originals_dir=originals)
    props = json.loads(paths["proposals_path"].read_text())
    model = json.loads(
        (tmp_path / "review_model.json").read_text())
    return client, paths, app.test_client(), props, model


def _update_set(p):
    merged = {}
    for a in p["actions"]:
        if a["op"] == "update":
            merged.update(a["set"])
    return merged


def test_ui_page_loads_with_stores(mock_crm, tmp_path):
    _client, _paths, http, _props, model = _setup(mock_crm, tmp_path)
    resp = http.get("/")
    assert resp.status_code == 200
    assert "CRM Review System" in resp.text
    assert "Reset CRM" in resp.text
    assert model["stores"][0]["display_name"] in resp.text


def test_api_approve_writes_and_records(mock_crm, tmp_path):
    client, paths, http, props, _model = _setup(mock_crm, tmp_path)
    fix = next(p for p in props if p["problem"] == "needs_fix"
               and _update_set(p)
               and not any(a["op"] == "create" for a in p["actions"]))
    acct_id = fix["match"]["account_id"]
    resp = http.post("/api/decide_all",
                     json={"ids": [fix["id"]], "decision": "approved"})
    assert resp.get_json()["decided"] == {fix["id"]: "approved"}
    after = client.get_account(acct_id)
    for field, (_old, new) in _update_set(fix).items():
        if field == "parent_id":
            continue
        assert after[field] == new
    loaded = decisions_mod.load_decisions(paths["decisions_path"])
    assert loaded[fix["id"]]["applied"] is True


def test_api_match_confirm_writes_nothing(mock_crm, tmp_path):
    client, paths, http, _props, model = _setup(mock_crm, tmp_path)
    match_store = next(s for s in model["stores"]
                       if s["tag"] == "match")
    item_id = match_store["items"][0]["id"]
    assert item_id.startswith("match-")
    n_before = len(client.list_accounts())
    resp = http.post("/api/decide_all",
                     json={"ids": [item_id], "decision": "approved"})
    assert resp.get_json()["decided"] == {item_id: "approved"}
    assert len(client.list_accounts()) == n_before
    loaded = decisions_mod.load_decisions(paths["decisions_path"])
    assert loaded[item_id]["decision"] == "approved"


def test_api_reset_restores_and_clears(mock_crm, tmp_path):
    client, paths, http, props, _model = _setup(mock_crm, tmp_path)
    fix = next(p for p in props if p["problem"] == "needs_fix"
               and _update_set(p)
               and not any(a["op"] == "create" for a in p["actions"]))
    acct_id = fix["match"]["account_id"]
    before = client.get_account(acct_id)
    http.post("/api/decide_all",
              json={"ids": [fix["id"]], "decision": "approved"})
    assert client.get_account(acct_id) != before

    resp = http.post("/api/reset")
    body = resp.get_json()
    assert body["ok"] is True
    assert body["report"]["accounts_restored"] >= 1
    assert client.get_account(acct_id) == before
    assert decisions_mod.load_decisions(paths["decisions_path"]) == {}


def test_ui_reset_handler_surfaces_rebuild_error():
    """Regression (review 2.6): when the reset lands but the proposal
    rebuild fails, the API returns ok with a rebuild_error field;
    the page must branch on it instead of announcing success."""
    html = (ROOT / "src" / "review" / "ui.html").read_text(
        encoding="utf-8")
    assert "rebuild_error" in html
