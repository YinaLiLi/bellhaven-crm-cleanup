"""Daily pipeline: the one command a scheduler runs.

    python -m src.pipeline

Steps:
    1. Scrape the website            (src.scraper.run)
    2. Refresh the CRM snapshot      (src.crm.snapshot)
    3. Match + build proposals       (src.matching)
    4. Drop already-decided items    (src.state.decisions)
    5. Write data/proposals.json for the review app

The pipeline NEVER writes to the CRM. Writing happens only in the
review app, after a human approves a proposal. That separation is
what makes the daily run safe to schedule unattended.
"""

from __future__ import annotations


def main() -> None:
    raise NotImplementedError


if __name__ == "__main__":
    main()
