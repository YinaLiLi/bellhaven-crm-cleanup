"""Step 3 evaluation: review + write-back, against the mock CRM.

Run it with:  python -m src.evaluate_review

Spins up the mock CRM (tools/mock_crm.py) on a local port, runs the
real pipeline over it (snapshot -> prepare -> match -> proposals),
then exercises the review app the way a reviewer would - through
its HTTP routes and the same apply function the routes call:

- approving a proposal lands exactly the proposed change;
- approving a CHOW proposal creates the new account under the
  correct parent, preserves the old account, and links the two;
- rejecting a proposal writes nothing and is recorded;
- re-running the pipeline after decisions re-proposes none of the
  decided items;
- if an account drifts between proposal and approval, the apply
  aborts, writes nothing, and records nothing;
- applying the same proposal twice performs one write.

Prints a results table; exit code is non-zero if any check fails.
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from werkzeug.serving import make_server  # noqa: E402

from mock_crm import create_app as create_mock_app  # noqa: E402
from src import pipeline  # noqa: E402
from src.crm.client import CRMClient  # noqa: E402
from src.crm.snapshot import refresh_snapshot  # noqa: E402
from src.review.app import apply_proposal, create_app  # noqa: E402
from src.scraper import config  # noqa: E402
from src.state import decisions as decisions_mod  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str):
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="bellhaven-eval-"))
    paths = {
        "locations_path": config.OUTPUT_JSON,
        "snapshot_path": tmp / "crm_accounts.json",
        "decisions_path": tmp / "decisions.json",
        "proposals_path": tmp / "proposals.json",
    }
    server = make_server("127.0.0.1", 0, create_mock_app())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = CRMClient(
        token="eval-token",
        base_url=f"http://127.0.0.1:{server.server_port}/api/v1")
    try:
        refresh_snapshot(client, paths["snapshot_path"])
        pipeline.build_proposals(**paths)
        props = json.loads(paths["proposals_path"].read_text(
            encoding="utf-8"))
        by_kind: dict[str, list[dict]] = {}
        for p in props:
            by_kind.setdefault(p["kind"], []).append(p)

        # 1. Approving lands exactly the proposed change, per kind.
        landed = []
        for kind in ("update_fields", "reparent", "inactivate",
                     "mark_duplicate"):
            prop = by_kind[kind][0]
            apply_proposal(client, prop)
            after = client.get_account(prop["account_id"])
            landed.append(all(after[f] == new for f, (_o, new)
                              in prop["changes"].items()))
        check("approve_lands_change", all(landed),
              "update_fields, reparent, inactivate and mark_duplicate "
              "all verified field-by-field in the mock CRM")

        # 2. CHOW: new account created, old one preserved and linked.
        chow = by_kind["chow"][0]
        old_before = client.get_account(chow["account_id"])
        res = apply_proposal(client, chow)
        old_after = client.get_account(chow["account_id"])
        check("chow_preserves_old_account",
              old_after["parent_id"] == old_before["parent_id"]
              and old_after["lifetime_revenue"]
              == old_before["lifetime_revenue"]
              and old_after["outstanding_ar"]
              == old_before["outstanding_ar"]
              and old_after["chow_current_account"]
              == res["created"]["id"]
              and res["created"]["parent_id"]
              == chow["create_fields"]["parent_id"],
              f"new account {res['created']['id']} under the correct "
              "parent; old account's parent/revenue/AR untouched; "
              "chow_current_account link set")

        # 3. Create lands once; a second apply creates nothing new.
        create = by_kind["create"][0]
        apply_proposal(client, create)
        second = apply_proposal(client, create)
        n = len(client.list_accounts(
            q=create["create_fields"]["name"],
            zip=create["create_fields"]["zip"]))
        check("create_applied_once",
              second.get("already_applied") is True and n == 1,
              f"accounts matching the created facility after two "
              f"applies: {n}")

        # 4. Reject (via the review app) writes nothing, is recorded.
        app = create_app(client=client,
                         proposals_path=paths["proposals_path"],
                         decisions_path=paths["decisions_path"])
        http = app.test_client()
        target = by_kind["inactivate"][1]
        before = client.get_account(target["account_id"])
        http.post(f"/decide/{target['id']}/rejected")
        loaded = decisions_mod.load_decisions(paths["decisions_path"])
        check("reject_writes_nothing",
              client.get_account(target["account_id"]) == before
              and loaded[target["id"]]["decision"] == "rejected",
              "account byte-identical after rejection; decision "
              "recorded in the store")

        # 5. Approve through the app, then re-run: nothing decided
        #    is re-proposed.
        via_http = by_kind["update_fields"][1]
        http.post(f"/decide/{via_http['id']}/approved")
        decided_ids = {target["id"], via_http["id"]}
        pipeline.build_proposals(**paths)
        props2 = json.loads(paths["proposals_path"].read_text(
            encoding="utf-8"))
        check("rerun_skips_decided",
              not (decided_ids & {p["id"] for p in props2}),
              f"{len(props)} proposals before decisions, "
              f"{len(props2)} after, 0 decided ones re-proposed")

        # 6. Drift: a third value appears before approval.
        drift = next(p for p in props2 if p["kind"] == "update_fields")
        field = next(iter(drift["changes"]))
        client.update_account(drift["account_id"], {field: "DRIFTED"})
        resp = http.post(f"/decide/{drift['id']}/approved")
        loaded = decisions_mod.load_decisions(paths["decisions_path"])
        check("drift_aborts_apply",
              b"DRIFT" in resp.data
              and client.get_account(drift["account_id"])[field]
              == "DRIFTED"
              and drift["id"] not in loaded,
              "apply aborted with a drift message; the drifted "
              "value was not overwritten; no decision recorded")
    finally:
        server.shutdown()
        thread.join(timeout=5)

    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n=== {'ALL STEP 3 CHECKS PASSED' if not failed else 'FAILED: ' + ', '.join(failed)} ===")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
