"""Client for the Bellhaven CRM sandbox API.

API surface (from the API's own OpenAPI spec at /api/openapi.json):
    GET   /api/v1/accounts            list accounts (q / city / state / zip)
    POST  /api/v1/accounts            create account
    GET   /api/v1/accounts/{id}       get one account
    PATCH /api/v1/accounts/{id}       update account
    GET   /api/v1/me                  whose token is this

Authentication is the personal API token issued on the assessment's
start page, sent as a bearer token. The token is read from the
BELLHAVEN_CRM_TOKEN environment variable - it is never written into
this repository.

Account fields used by this project (per the assessment brief):
name, street/city/state/zip, parent_id, status (Active / Inactive /
Needs Review), note, lifetime_revenue, outstanding_ar,
duplicate_of_account, chow_current_account.

STATUS: interface defined; implementation is the next build step.
"""

from __future__ import annotations

import os

import requests

from ..scraper import config

API_BASE = config.BASE_URL + "/api/v1"


class CRMClient:
    def __init__(self, token: str | None = None):
        self.token = token or os.environ.get("BELLHAVEN_CRM_TOKEN")
        if not self.token:
            raise RuntimeError(
                "BELLHAVEN_CRM_TOKEN is not set - the CRM API needs the "
                "personal token from the assessment start page.")
        self.session = requests.Session()
        self.session.headers.update(
            {"Authorization": f"Bearer {self.token}"})

    def list_accounts(self, **filters) -> list[dict]:
        """All accounts (the sandbox holds ~120; paginate if needed)."""
        raise NotImplementedError

    def get_account(self, account_id: str) -> dict:
        raise NotImplementedError

    def create_account(self, fields: dict) -> dict:
        raise NotImplementedError

    def update_account(self, account_id: str, fields: dict) -> dict:
        raise NotImplementedError
