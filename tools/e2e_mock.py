"""End-to-end run against the mock CRM, over real HTTP.

    python tools/e2e_mock.py

Starts the mock CRM and the review app as two live servers, then
drives the whole flow the way it will run for real:

    snapshot -> prepare -> match -> proposals -> review app
    -> approve two proposals, reject one -> verify the CRM state
    -> re-run the pipeline -> decided proposals stay gone

Everything happens in a temp directory; the project's real data
files are not touched. Prints a summary and exits non-zero on any
mismatch.
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
from pathlib import Path

import requests
from werkzeug.serving import make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mock_crm import create_app as create_mock_app  # noqa: E402
from src import pipeline  # noqa: E402
from src.crm.client import CRMClient  # noqa: E402
from src.crm.snapshot import refresh_snapshot  # noqa: E402
from src.review.app import create_app as create_review_app  # noqa: E402
from src.scraper import config  # noqa: E402
from src.state import decisions as decisions_mod  # noqa: E402


def _serve(app):
    server = make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="bellhaven-e2e-"))
    paths = {
        "locations_path": config.OUTPUT_JSON,
        "snapshot_path": tmp / "crm_accounts.json",
        "decisions_path": tmp / "decisions.json",
        "proposals_path": tmp / "proposals.json",
    }
    mock_server, mock_thread, mock_url = _serve(create_mock_app())
    client = CRMClient(token="e2e-token", base_url=f"{mock_url}/api/v1")
    review_server = review_thread = None
    try:
        n = refresh_snapshot(client, paths["snapshot_path"])
        summary = pipeline.build_proposals(**paths)
        props = json.loads(paths["proposals_path"].read_text(
            encoding="utf-8"))
        print(f"snapshot: {n} accounts; pipeline: {summary}")

        review_app = create_review_app(
            client=client, proposals_path=paths["proposals_path"],
            decisions_path=paths["decisions_path"])
        review_server, review_thread, review_url = _serve(review_app)
        page = requests.get(review_url + "/", timeout=10)
        assert page.status_code == 200 and "CRM Review System" in page.text
        classic = requests.get(review_url + "/classic", timeout=10)
        assert classic.status_code == 200 and "needs_fix" in classic.text

        def by_problem(tag):
            return [p for p in props if p["problem"] == tag]

        def update_set(p):
            merged = {}
            for a in p["actions"]:
                if a["op"] == "update":
                    merged.update(a["set"])
            return merged

        approve = [[p for p in by_problem("needs_fix")
                    if not any(a["op"] == "create" for a in p["actions"])
                    and "parent_id" not in update_set(p)][0],
                   by_problem("missing_in_crm")[0]]
        reject = by_problem("not_on_website")[0]
        for p in approve:
            r = requests.post(
                f"{review_url}/decide/{p['id']}/approved", timeout=10)
            assert r.status_code == 200, r.status_code
        r = requests.post(
            f"{review_url}/decide/{reject['id']}/rejected", timeout=10)
        assert r.status_code == 200

        # Verify: approved changes landed, rejected one did not.
        fix = approve[0]
        after = client.get_account(fix["match"]["account_id"])
        for field, (_old, new) in update_set(fix).items():
            assert after[field] == new, (field, after[field], new)
        create_fields = next(a["fields"] for a in approve[1]["actions"]
                             if a["op"] == "create")
        created = client.list_accounts(
            q=create_fields["name"], zip=create_fields["zip"])
        assert len(created) == 1
        rejected_acct = client.get_account(reject["match"]["account_id"])
        assert rejected_acct["status"] == "Active"
        loaded = decisions_mod.load_decisions(paths["decisions_path"])
        assert loaded[fix["id"]]["applied"] is True
        assert loaded[reject["id"]]["decision"] == "rejected"

        # Re-run: decided proposals are not proposed again.
        summary2 = pipeline.build_proposals(**paths)
        props2 = json.loads(paths["proposals_path"].read_text(
            encoding="utf-8"))
        decided = {p["id"] for p in approve} | {reject["id"]}
        assert not (decided & {p["id"] for p in props2})
        print(f"re-run: {summary2}")
        print("END-TO-END OK: approvals landed, rejection wrote "
              "nothing, re-run proposed nothing already decided.")
        return 0
    finally:
        for server, thread in ((review_server, review_thread),
                               (mock_server, mock_thread)):
            if server is not None:
                server.shutdown()
                thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
