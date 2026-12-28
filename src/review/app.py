"""Local review app (Flask).

Run it with:  python -m src.review.app   (then open localhost:5000)

One page lists every undecided proposal, in the queue order the
pipeline wrote them (highest-risk changes first, then the matches
the matcher was least sure about). Each proposal shows the website
evidence and the current CRM state side by side, the exact field
changes, and Approve / Reject buttons.

- Approve -> the change is written to the CRM through the CRM
  client, and only then recorded as applied in the decisions store.
- Reject  -> recorded in the decisions store; nothing is written.
- Nothing reaches the CRM without a click here. There is no
  auto-apply path anywhere in the project.

Applying is read-check-write. Immediately before a write, the
account is re-read from the API and compared with the values the
proposal was based on:

- already equal to the proposed end state -> the write is skipped
  (the change has, in effect, already happened);
- equal to the snapshot value -> the write goes ahead;
- anything else -> the account has DRIFTED since the snapshot;
  the apply aborts with a clear message and nothing is written or
  recorded, so the next pipeline run re-proposes from fresh data.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

from flask import Flask, redirect, request, url_for

from ..crm.client import CRMClient, CRMError
from ..crm.reset import reset_crm
from ..matching import rules
from ..scraper import config
from ..state import decisions as decisions_mod


class DriftError(RuntimeError):
    """The live account no longer matches the proposal's basis."""


def _check_patch_fields(current: dict, changes: dict) -> dict:
    """Compare a fresh account read against a proposal's changes.

    Returns the fields still needing a write. Raises DriftError if
    any field holds a third value - neither what the proposal was
    based on nor what it proposes.
    """
    to_write = {}
    for field, (old, new) in changes.items():
        now = current.get(field)
        if now == new:
            continue                      # already in the end state
        if now != old:
            raise DriftError(
                f"field {field!r} drifted: proposal was based on "
                f"{old!r}, the account now holds {now!r}, and the "
                f"proposal wants {new!r}. Nothing was written; "
                "re-run the pipeline for a fresh proposal.")
        to_write[field] = new
    return to_write


def apply_proposal(client: CRMClient, proposal: dict) -> dict:
    """Write one approved proposal to the CRM. Returns the API result.

    A proposal is an ordered list of actions - creates and field
    updates, the only two operations the CRM supports - and they are
    executed in order. An update value of "$created" resolves to the
    id of the account an earlier create action in the same proposal
    produced (the CHOW link). Every update is read-check-write via
    _check_patch_fields, and a create first checks whether the
    account already exists, so applying the same proposal twice
    performs the writes once.

    Raises DriftError or CRMError; the caller records the decision
    only when this returns.
    """
    created = None
    patched = None
    contact_created = None
    contact_patched = None
    last_current = None
    # A create followed by an update that links the old account to
    # "$created" is a CHOW: the old account must be drift-checked
    # before anything is created.
    has_chow_link = any(
        a["op"] == "update"
        and a["set"].get("chow_current_account", [None, None])[1]
        == "$created"
        for a in proposal["actions"])

    for action in proposal["actions"]:
        if action["op"] == "create":
            fields = action["fields"]
            old_id = proposal["match"].get("account_id")
            if has_chow_link and old_id:
                # A create that replaces an existing account (CHOW):
                # the old account must not have drifted - or already
                # been linked - since the proposal was built.
                current_old = client.get_account(old_id)
                last_current = current_old
                if current_old.get("chow_current_account"):
                    # A previous run created the replacement and set
                    # the link, but may have stopped before the later
                    # actions (e.g. the new account's contact). Resolve
                    # the replacement and fall through: the remaining
                    # actions are idempotent, so they still run and
                    # verify instead of being skipped.
                    created = client.get_account(
                        current_old["chow_current_account"])
                    continue
                snap = proposal["match"].get("account") or {}
                if snap.get("parent_id") is not None \
                        and current_old.get("parent_id") \
                        != snap["parent_id"]:
                    raise DriftError(
                        f"account {old_id} drifted: its parent was "
                        f"{snap['parent_id']!r} when proposed and is "
                        f"now {current_old.get('parent_id')!r}. "
                        "Nothing was written; re-run the pipeline "
                        "for a fresh proposal.")
            existing = client.list_accounts(
                q=fields["name"], zip=fields["zip"])
            found = None
            for acct in existing:
                # Only an Active account counts as "already created".
                # An Inactive namesake (e.g. a leftover a reset
                # inactivated) must not be silently reused: the
                # proposal would report success while the store
                # stays Inactive.
                if acct.get("name") == fields["name"] \
                        and acct.get("street") == fields["street"] \
                        and acct.get("parent_id") == fields["parent_id"] \
                        and acct.get("status") == "Active":
                    found = acct
                    break
            if found is not None:
                created = found
                if len(proposal["actions"]) == 1:
                    return {"already_applied": True, "account": found}
            else:
                created = client.create_account(fields)

        elif action["op"] == "update":
            account_id = action["account_id"]
            current = client.get_account(account_id)
            last_current = current
            resolved = {}
            for field, (old, new) in action["set"].items():
                if new == "$created":
                    if created is None:
                        raise DriftError(
                            "proposal refers to $created but no "
                            "account was created; nothing written.")
                    new = created.get("id") or created.get("account_id")
                resolved[field] = (old, new)
            to_write = _check_patch_fields(current, resolved)
            if to_write:
                patched = client.update_account(account_id, to_write)

        elif action["op"] == "update_contact":
            # Same read-check-write discipline as account updates.
            current = client.get_contact(action["contact_id"])
            to_write = _check_patch_fields(current, action["set"])
            if to_write:
                contact_patched = client.update_contact(
                    action["contact_id"], to_write)

        elif action["op"] == "create_contact":
            fields = dict(action["fields"])
            if fields.get("account_id") == "$created":
                # A contact that belongs to the account this same
                # proposal creates (CHOW): resolve the placeholder.
                if created is None:
                    raise DriftError(
                        "proposal refers to $created but no account "
                        "was created; nothing written.")
                fields["account_id"] = (created.get("id")
                                         or created.get("account_id"))
            existing = client.list_contacts(
                account_id=fields["account_id"])
            found = next(
                (c for c in existing
                 if c.get("account_id") == fields["account_id"]
                 and c.get("is_active", True)
                 and (c.get("title") or "").strip().lower()
                 == "administrator"
                 and (c.get("name") or "").strip().lower()
                 == fields["name"].strip().lower()),
                None)
            if found is not None:
                contact_created = found
            else:
                contact_created = client.create_contact(fields)

    result: dict = {}
    if contact_created is not None:
        result["contact_created"] = contact_created
    if contact_patched is not None:
        result["contact_updated"] = contact_patched
    if created is not None:
        result["created"] = created
    if patched is not None:
        result["updated"] = patched
        result["patched"] = patched
    if not result:
        return {"already_applied": True, "account": last_current}
    return result


# ---------------------------------------------------------------------

def _fmt(value) -> str:
    if value is None:
        return "<em>(empty)</em>"
    return html.escape(str(value))


def _render_proposal(p: dict) -> str:
    match = p["match"]
    web = match.get("location") or {}
    crm = match.get("account") or {}
    comp = match.get("comparison") or {}
    comp_txt = ", ".join(f"{k}: {v}" for k, v in comp.items()
                         if k != "score") or "n/a"
    rows = []
    for i, action in enumerate(p["actions"], start=1):
        if action["op"] == "create_contact":
            rows.append(f"<tr><td colspan='3'><strong>Action {i}: "
                        "create a contact</strong></td></tr>")
            rows += [
                f"<tr><td>{html.escape(k)}</td><td></td>"
                f"<td>{_fmt(v)}</td></tr>"
                for k, v in action["fields"].items()
                if k != "account_id"]
        elif action["op"] == "update_contact":
            rows.append(f"<tr><td colspan='3'><strong>Action {i}: "
                        "update contact "
                        f"{html.escape(str(action['contact_id']))}"
                        "</strong></td></tr>")
            rows += [
                f"<tr><td>{html.escape(f)}</td><td>{_fmt(old)}</td>"
                f"<td>{_fmt(new)}</td></tr>"
                for f, (old, new) in action["set"].items()]
        elif action["op"] == "create":
            rows.append(f"<tr><td colspan='3'><strong>Action {i}: "
                        "create a new account</strong></td></tr>")
            rows += [
                f"<tr><td>{html.escape(k)}</td><td></td>"
                f"<td>{_fmt(v)}</td></tr>"
                for k, v in action["fields"].items()
                if k not in ("note",)]
        else:
            rows.append(f"<tr><td colspan='3'><strong>Action {i}: "
                        "update account "
                        f"{html.escape(str(action['account_id']))}"
                        "</strong></td></tr>")
            rows += [
                f"<tr><td>{html.escape(f)}</td><td>{_fmt(old)}</td>"
                f"<td>{_fmt(new)}</td></tr>"
                for f, (old, new) in action["set"].items()]
    changes_rows = "".join(rows)
    notes = "".join(f"<p class='rule'>{html.escape(n)}</p>"
                    for n in p["rule_notes"])
    title = (web.get("name") or crm.get("name")
             or match.get("account_id") or "proposal")
    problem_txt = p["problem"]
    return f"""
    <section class="card">
      <h2><span class="kind">{html.escape(problem_txt)}</span>
          {html.escape(str(title))}
          <small>({html.escape(match.get('band') or '')})</small></h2>
      <p>Website: {_fmt(web.get('name'))} - {_fmt(web.get('street'))},
         {_fmt(web.get('city'))}, {_fmt(web.get('state'))}
         {_fmt(web.get('zip'))}
         {'<a href="' + html.escape(web['source_url']) + '">source</a>'
          if web.get('source_url') else ''}</p>
      <p>CRM: {_fmt(crm.get('name'))} (id {_fmt(crm.get('id'))},
         parent {_fmt(crm.get('parent_id'))},
         status {_fmt(crm.get('status'))},
         revenue {_fmt(crm.get('lifetime_revenue'))},
         AR {_fmt(crm.get('outstanding_ar'))})</p>
      <p>Field comparison: {html.escape(comp_txt)}</p>
      {notes}
      <table><tr><th>Field</th><th>CRM now</th><th>Proposed</th></tr>
      {changes_rows}</table>
      <form method="post"
            action="{url_for('decide', proposal_id=p['id'], decision='approved')}">
        <button class="approve" type="submit">Approve &amp; write to CRM</button>
      </form>
      <form method="post"
            action="{url_for('decide', proposal_id=p['id'], decision='rejected')}">
        <button class="reject" type="submit">Reject</button>
      </form>
    </section>"""


_PAGE = """<!doctype html>
<html><head><title>Bellhaven CRM cleanup - review</title>
<style>
body {{ font-family: sans-serif; margin: 2em auto; max-width: 60em; }}
.card {{ border: 1px solid #999; border-radius: 8px; padding: 1em;
        margin-bottom: 1.5em; }}
.kind {{ background: #345; color: #fff; padding: 0.1em 0.5em;
        border-radius: 4px; font-size: 0.8em; }}
table {{ border-collapse: collapse; margin: 0.5em 0; }}
td, th {{ border: 1px solid #ccc; padding: 0.2em 0.6em; }}
form {{ display: inline; }}
.approve {{ background: #175; color: #fff; }}
.rule {{ color: #633; }}
.msg {{ background: #ffd; border: 1px solid #aa0; padding: 0.5em; }}
</style></head><body>
<h1>Bellhaven CRM cleanup - proposals awaiting review</h1>
{msg}
{cards}
</body></html>"""


_UI_PATH = Path(__file__).with_name("ui.html")


def create_app(client: CRMClient | None = None,
               proposals_path: Path | None = None,
               decisions_path: Path | None = None,
               model_path: Path | None = None,
               originals_dir: Path | None = None) -> Flask:
    proposals_path = proposals_path or config.PROPOSALS_JSON
    model_path = model_path or proposals_path.with_name(
        "review_model.json")
    originals_dir = originals_dir or (config.DATA_DIR / "original")
    app = Flask(__name__)
    app.config["CRM_CLIENT"] = client

    def get_client() -> CRMClient:
        if app.config["CRM_CLIENT"] is None:
            app.config["CRM_CLIENT"] = CRMClient()
        return app.config["CRM_CLIENT"]

    def all_proposals() -> list[dict]:
        if not proposals_path.exists():
            return []
        return json.loads(proposals_path.read_text(encoding="utf-8"))

    def open_proposals() -> list[dict]:
        decided = decisions_mod.load_decisions(decisions_path)
        return decisions_mod.filter_undecided(all_proposals(), decided)

    def _decide_one(item_id: str, decision: str):
        """Record one decision; apply first when it is an approval.

        Returns (ok, message). A "match-" item is a clean-match
        confirmation: it records the decision and writes nothing.
        """
        if decision not in ("approved", "rejected"):
            return False, f"Unknown decision {decision!r}."
        decided = decisions_mod.load_decisions(decisions_path)
        if item_id in decided:
            return False, "That item is already decided."
        if item_id.startswith("match-"):
            decisions_mod.record_decision(
                item_id, decision, path=decisions_path)
            return True, ("Match confirmation recorded; nothing was "
                          "written to the CRM.")
        if item_id.endswith(":flip"):
            # The alternative direction of a duplicate proposal:
            # keep the account the proposal would inactivate and
            # mark the proposal's survivor as the duplicate instead.
            # The flipped proposal is built from the survivor's
            # CURRENT record, so the usual drift check applies.
            base = next(
                (p for p in all_proposals()
                 if p["id"] == item_id[:-len(":flip")]), None)
            if base is None or base["problem"] != "duplicate":
                return False, "Unknown item."
            if decision == "rejected":
                decisions_mod.record_decision(
                    item_id, "rejected", path=decisions_path)
                return True, "Rejected; nothing was written."
            surv_id = base["match"].get("survivor_id")
            loser_id = base["match"].get("account_id")
            client = get_client()
            try:
                current = client.get_account(surv_id)
            except CRMError as exc:
                return False, f"CRM error, nothing recorded: {exc}"
            plan = rules.plan_duplicate(
                {"id": loser_id,
                 "name": base["match"].get("account_name")},
                {"id": surv_id, "name": current.get("name")})
            flipped = {
                "id": item_id, "problem": "duplicate",
                "match": {"account_id": surv_id,
                          "survivor_id": loser_id},
                "actions": [{"op": "update", "account_id": surv_id,
                             "set": {
                                 f: [current.get(f), v]
                                 for f, v in plan["patch"].items()}}],
                "rule_notes": [plan["reason"]]}
            try:
                result = apply_proposal(client, flipped)
            except DriftError as exc:
                return False, f"DRIFT: {exc}"
            except CRMError as exc:
                return False, f"CRM error, nothing recorded: {exc}"
            decisions_mod.record_decision(
                item_id, "approved", applied=True, crm_result=result,
                path=decisions_path)
            decisions_mod.record_decision(
                base["id"], "rejected", path=decisions_path)
            return True, ("Approved and written to the CRM "
                          "(kept the other version).")
        proposal = next(
            (p for p in all_proposals() if p["id"] == item_id), None)
        if proposal is None:
            return False, "Unknown item."
        if decision == "rejected":
            decisions_mod.record_decision(
                item_id, "rejected", path=decisions_path)
            return True, "Rejected; nothing was written."
        try:
            result = apply_proposal(get_client(), proposal)
        except DriftError as exc:
            return False, f"DRIFT: {exc}"
        except CRMError as exc:
            return False, f"CRM error, nothing recorded: {exc}"
        decisions_mod.record_decision(
            item_id, "approved", applied=True, crm_result=result,
            path=decisions_path)
        if proposal["problem"] == "duplicate":
            # The flip alternative is superseded by this approval.
            decisions_mod.record_decision(
                item_id + ":flip", "rejected", path=decisions_path)
        return True, "Approved and written to the CRM."

    @app.get("/")
    def index():
        model = {"stores": [], "scraped": ""}
        if model_path.exists():
            model = json.loads(model_path.read_text(encoding="utf-8"))
        decided = {
            k: v["decision"]
            for k, v in decisions_mod.load_decisions(
                decisions_path).items()}
        page = _UI_PATH.read_text(encoding="utf-8")
        page = page.replace(
            "__DATA__", json.dumps(model["stores"],
                                   ensure_ascii=False))
        page = page.replace("__DECIDED__", json.dumps(decided))
        page = page.replace("__SCRAPED__", model.get("scraped", ""))
        return page

    @app.get("/classic")
    def classic():
        msg = request.args.get("msg", "")
        cards = "".join(
            _render_proposal(p) for p in open_proposals())
        if not cards:
            cards = "<p>No undecided proposals. </p>"
        return _PAGE.format(
            msg=f"<p class='msg'>{html.escape(msg)}</p>" if msg else "",
            cards=cards)

    @app.post("/decide/<proposal_id>/<decision>")
    def decide(proposal_id: str, decision: str):
        _ok, msg = _decide_one(proposal_id, decision)
        return redirect(url_for("classic", msg=msg))

    @app.post("/api/decide_all")
    def api_decide_all():
        body = request.get_json(force=True) or {}
        decided_out: dict = {}
        errors: dict = {}
        for item_id in body.get("ids", []):
            ok, msg = _decide_one(item_id, body.get("decision"))
            if ok:
                decided_out[item_id] = body["decision"]
            else:
                errors[item_id] = msg
        goto = None
        ids = body.get("ids", [])
        if len(ids) == 1 and body.get("decision") == "approved" \
                and ids[0] in decided_out:
            # A single confirmed duplicate version: the kept
            # account's own field fixes are the related next page.
            # Rebuild from the live CRM (the confirm just wrote to
            # it), so the kept account reclassifies as a normal
            # store, and send the client straight to it.
            item_id = ids[0]
            base_id = item_id[:-len(":flip")] \
                if item_id.endswith(":flip") else item_id
            base = next((p for p in all_proposals()
                         if p["id"] == base_id), None)
            if base is not None and base["problem"] == "duplicate":
                kept_id = base["match"].get("account_id") \
                    if item_id.endswith(":flip") \
                    else base["match"].get("survivor_id")
                try:
                    from .. import pipeline
                    from ..crm.snapshot import refresh_snapshot
                    snapshot_path = proposals_path.with_name(
                        "crm_accounts.json")
                    refresh_snapshot(get_client(), snapshot_path)
                    pipeline.build_proposals(
                        snapshot_path=snapshot_path,
                        decisions_path=decisions_path,
                        proposals_path=proposals_path)
                    model = json.loads(
                        model_path.read_text(encoding="utf-8"))
                    if any(s["key"] == "acct-" + str(kept_id)
                           for s in model["stores"]):
                        goto = "acct-" + str(kept_id)
                except Exception:
                    goto = None   # the confirm itself already landed
        return {"ok": not errors, "decided": decided_out,
                "errors": errors, "goto": goto}

    @app.post("/api/reset")
    def api_reset():
        try:
            accounts_original = json.loads(
                (originals_dir / "crm_accounts_original.json")
                .read_text(encoding="utf-8"))
            contacts_original = json.loads(
                (originals_dir / "crm_contacts_original.json")
                .read_text(encoding="utf-8"))
            report = reset_crm(get_client(), accounts_original,
                               contacts_original)
        except FileNotFoundError as exc:
            return {"ok": False,
                    "error": f"Original snapshot missing: {exc}"}
        except CRMError as exc:
            return {"ok": False,
                    "error": f"CRM error during reset: {exc}"}
        decisions_mod.clear_decisions(decisions_path)
        from .. import pipeline
        from ..crm.snapshot import refresh_snapshot
        snapshot_path = proposals_path.with_name("crm_accounts.json")
        try:
            refresh_snapshot(get_client(), snapshot_path)
            summary = pipeline.build_proposals(
                snapshot_path=snapshot_path,
                decisions_path=decisions_path,
                proposals_path=proposals_path)
        except Exception as exc:  # the CRM reset itself already landed
            return {"ok": True, "report": report,
                    "rebuild_error": str(exc)}
        return {"ok": True, "report": report, "summary": summary}

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000)
