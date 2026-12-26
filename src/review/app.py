"""Local review app (Flask).

Run it with:  python -m src.review.app   (then open localhost:5000)

One page lists every undecided proposal. Each proposal shows the
website evidence and the current CRM state side by side, the exact
field changes, and Approve / Reject buttons.

Queue order is deliberate: highest-risk changes first (ownership /
re-parent, creates, inactivations), then the most uncertain matches
(smallest margin, score nearest a threshold). The reviewer's
attention is the scarcest resource in the system; the order spends
it where a mistake costs most and where the matcher is least sure.

- Approve -> the change is written to the CRM through the CRM client,
  and only then recorded as applied in the decisions store.
- Reject  -> recorded in the decisions store; nothing is written.
- Nothing reaches the CRM without a click here. There is no
  auto-apply path anywhere in the project.

STATUS: next build step.
"""

from __future__ import annotations


def create_app():
    raise NotImplementedError


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000)
