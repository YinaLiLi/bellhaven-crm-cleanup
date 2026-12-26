"""Client for the Bellhaven CRM sandbox API.

API surface (from the API's own OpenAPI spec at /api/openapi.json):
    GET   /api/v1/accounts            list accounts (q / city / state /
                                      zip / street / parent_id filters,
                                      page + page_size pagination)
    POST  /api/v1/accounts            create account (201)
    GET   /api/v1/accounts/{id}       get one account
    PATCH /api/v1/accounts/{id}       update account
    GET   /api/v1/me                  whose token is this

Authentication is the personal API token issued on the assessment's
start page, sent as a bearer token. The token is read from the
BELLHAVEN_CRM_TOKEN environment variable - it is never written into
this repository. The base URL defaults to the assessment site and
can be overridden with BELLHAVEN_CRM_BASE_URL (the local mock CRM
used in tests does exactly that).

Account fields used by this project (per the assessment brief):
name, street/city/state/zip, parent_id, status (Active / Inactive /
Needs Review), note, lifetime_revenue, outstanding_ar,
duplicate_of_account, chow_current_account.
"""

from __future__ import annotations

import os

import requests

from ..scraper import config

API_BASE = config.BASE_URL + "/api/v1"
_PAGE_SIZE = 100


class CRMError(RuntimeError):
    """An API call failed; the message carries status and body."""


class CRMClient:
    def __init__(self, token: str | None = None,
                 base_url: str | None = None):
        self.token = token or os.environ.get("BELLHAVEN_CRM_TOKEN")
        if not self.token:
            raise RuntimeError(
                "BELLHAVEN_CRM_TOKEN is not set - the CRM API needs the "
                "personal token from the assessment start page.")
        self.base_url = (base_url
                         or os.environ.get("BELLHAVEN_CRM_BASE_URL")
                         or API_BASE).rstrip("/")
        self.session = requests.Session()
        self.session.headers.update(
            {"Authorization": f"Bearer {self.token}"})

    # -- plumbing -----------------------------------------------------

    def _request(self, method: str, path: str,
                 **kwargs) -> requests.Response:
        try:
            resp = self.session.request(
                method, f"{self.base_url}{path}",
                timeout=config.REQUEST_TIMEOUT_SECONDS, **kwargs)
        except requests.RequestException as exc:
            raise CRMError(f"{method} {path} failed: {exc}") from exc
        if resp.status_code >= 400:
            raise CRMError(
                f"{method} {path} -> HTTP {resp.status_code}: "
                f"{resp.text[:300]}")
        return resp

    # -- API ----------------------------------------------------------

    def me(self) -> dict:
        """Return the identity the token belongs to."""
        return self._request("GET", "/me").json()

    def list_accounts(self, **filters) -> list[dict]:
        """All accounts matching the filters, following pagination.

        The list endpoint is paged (default page_size 50), so this
        walks pages until a short page or the reported total says
        the end is reached. The response envelope is not pinned by
        the spec, so a bare list and the common {"items": [...],
        "total": n} shapes are both accepted.
        """
        params = {k: v for k, v in filters.items() if v not in (None, "")}
        accounts: list[dict] = []
        page = 1
        while True:
            payload = self._request(
                "GET", "/accounts",
                params={**params, "page": page,
                        "page_size": _PAGE_SIZE}).json()
            if isinstance(payload, list):
                batch, total = payload, None
            else:
                batch = next(
                    (payload[k] for k in ("items", "results", "data",
                                         "accounts")
                     if isinstance(payload.get(k), list)), [])
                total = payload.get("total")
            accounts.extend(batch)
            if len(batch) < _PAGE_SIZE:
                break
            if total is not None and len(accounts) >= total:
                break
            page += 1
        return accounts

    def get_account(self, account_id: str) -> dict:
        return self._request("GET", f"/accounts/{account_id}").json()

    def create_account(self, fields: dict) -> dict:
        return self._request("POST", "/accounts", json=fields).json()

    def update_account(self, account_id: str, fields: dict) -> dict:
        return self._request(
            "PATCH", f"/accounts/{account_id}", json=fields).json()
