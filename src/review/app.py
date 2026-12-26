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

    Raises DriftError (nothing written) or CRMError (API failure);
    the caller records the decision only when this returns.
    """
    kind = proposal["kind"]

    if kind == "create":
        fields = proposal["create_fields"]
        existing = client.list_accounts(
            q=fields["name"], zip=fields["zip"])
        for acct in existing:
            if acct.get("name") == fields["name"] \
                    and acct.get("street") == fields["street"] \
                    and acct.get("parent_id") == fields["parent_id"]:
                return {"already_applied": True, "account": acct}
        return {"created": client.create_account(fields)}

    account_id = proposal["account_id"]
    current = client.get_account(account_id)

    if kind == "chow":
        old_parent = proposal["changes"]["parent_id"][0]
        if current.get("chow_current_account"):
            return {"already_applied": True, "account": current}
        if current.get("parent_id") != old_parent:
            raise DriftError(
                f"account {account_id} drifted: its parent was "
                f"{old_parent!r} when proposed and is now "
                f"{current.get('parent_id')!r}. Nothing was written; "
                "re-run the pipeline for a fresh proposal.")
        created = client.create_account(proposal["create_fields"])
        updated = client.update_account(
            account_id, {"chow_current_account": created["id"]})
        return {"created": created, "patched": updated}

    # PATCH kinds: update_fields / reparent / mark_duplicate /
    # inactivate all reduce to "set these fields to these values".
    to_write = _check_patch_fields(current, proposal["changes"])
    if not to_write:
        return {"already_applied": True, "account": current}
    return {"updated": client.update_account(account_id, to_write)}


# ---------------------------------------------------------------------

def _fmt(value) -> str:
    if value is None:
        return "<em>(empty)</em>"
    return html.escape(str(value))


def _render_proposal(p: dict) -> str:
    ev = p["evidence"]
    web = ev.get("website") or {}
    crm = ev.get("crm") or {}
    comp = ev.get("comparison") or {}
    comp_txt = ", ".join(f"{k}: {v}" for k, v in comp.items()
                         if k != "score") or "n/a"
    changes_rows = "".join(
        f"<tr><td>{html.escape(f)}</td><td>{_fmt(old)}</td>"
        f"<td>{_fmt(new)}</td></tr>"
        for f, (old, new) in p["changes"].items())
    if p["create_fields"]:
        cf = "".join(f"<tr><td>{html.escape(k)}</td><td></td>"
                     f"<td>{_fmt(v)}</td></tr>"
                     for k, v in p["create_fields"].items()
                     if k not in ("note",))
        changes_rows += cf
    notes = "".join(f"<p class='rule'>{html.escape(n)}</p>"
                    for n in p["rule_notes"])
    title = (web.get("name") or crm.get("name") or p["account_id"]
             or "proposal")
    return f"""
    <section class="card">
      <h2><span class="kind">{html.escape(p['kind'])}</span>
          {html.escape(str(title))}
          <small>({html.escape(p['band'] or '')})</small></h2>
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


def create_app(client: CRMClient | None = None,
               proposals_path: Path | None = None,
               decisions_path: Path | None = None) -> Flask:
    proposals_path = proposals_path or config.PROPOSALS_JSON
    app = Flask(__name__)
    app.config["CRM_CLIENT"] = client

    def get_client() -> CRMClient:
        if app.config["CRM_CLIENT"] is None:
            app.config["CRM_CLIENT"] = CRMClient()
        return app.config["CRM_CLIENT"]

    def open_proposals() -> list[dict]:
        if not proposals_path.exists():
            return []
        all_p = json.loads(proposals_path.read_text(encoding="utf-8"))
        decided = decisions_mod.load_decisions(decisions_path)
        return decisions_mod.filter_undecided(all_p, decided)

    @app.get("/")
    def index():
        msg = request.args.get("msg", "")
        cards = "".join(_render_proposal(p) for p in open_proposals())
        if not cards:
            cards = "<p>No undecided proposals. </p>"
        return _PAGE.format(
            msg=f"<p class='msg'>{html.escape(msg)}</p>" if msg else "",
            cards=cards)

    @app.post("/decide/<proposal_id>/<decision>")
    def decide(proposal_id: str, decision: str):
        proposal = next(
            (p for p in open_proposals() if p["id"] == proposal_id),
            None)
        if proposal is None:
            return redirect(url_for(
                "index", msg="That proposal is already decided."))
        if decision == "rejected":
            decisions_mod.record_decision(
                proposal_id, "rejected", path=decisions_path)
            return redirect(url_for(
                "index", msg=f"Rejected {proposal['kind']} "
                             f"({proposal_id}); nothing was written."))
        try:
            result = apply_proposal(get_client(), proposal)
        except DriftError as exc:
            return redirect(url_for("index", msg=f"DRIFT: {exc}"))
        except CRMError as exc:
            return redirect(url_for(
                "index", msg=f"CRM error, nothing recorded: {exc}"))
        decisions_mod.record_decision(
            proposal_id, "approved", applied=True, crm_result=result,
            path=decisions_path)
        return redirect(url_for(
            "index", msg=f"Approved and written: {proposal['kind']} "
                         f"({proposal_id})."))

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000)
