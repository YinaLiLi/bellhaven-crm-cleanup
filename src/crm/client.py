"""Client for the Bellhaven CRM sandbox API.

API surface (from the API's own OpenAPI spec at /api/openapi.json):
    GET   /api/v1/accounts            list accounts (q / city / state /
                                      zip / street / parent_id filters,
                                      page + page_size pagination)
    POST  /api/v1/accounts            create account (201)
    GET   /api/v1/accounts/{id}       get one account
    PATCH /api/v1/accounts/{id}       update account
    GET   /api/v1/contacts            list contacts
    POST  /api/v1/contacts            create contact
    GET   /api/v1/contacts/{id}       get one contact
    PATCH /api/v1/contacts/{id}       update contact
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

# The live API uses Salesforce-style field names (verified against
# /api/v1/me + a live account read, 2026-12-27): the id arrives as
# account_id and the address as billing_street / billing_city /
# billing_state / billing_zip. The rest of the project speaks the
# plain names, so this client translates at the boundary: reads gain
# the plain names as aliases, writes are sent under the wire names.
_WIRE_TO_PLAIN = {
    "account_id": "id",
    "billing_street": "street",
    "billing_city": "city",
    "billing_state": "state",
    "billing_zip": "zip",
}
_PLAIN_TO_WIRE = {v: k for k, v in _WIRE_TO_PLAIN.items() if k != "account_id"}


def _plain(account):
    """Add plain-name aliases to an account dict from the API."""
    if not isinstance(account, dict):
        return account
    out = dict(account)
    for wire, plain in _WIRE_TO_PLAIN.items():
        if plain not in out and wire in out:
            out[plain] = out[wire]
    return out


def _wire(fields: dict) -> dict:
    """Translate plain field names to the API's wire names for a write."""
    return {_PLAIN_TO_WIRE.get(k, k): v for k, v in fields.items()}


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
            accounts.extend(_plain(a) for a in batch)
            if len(batch) < _PAGE_SIZE:
                break
            if total is not None and len(accounts) >= total:
                break
            page += 1
        return accounts

    def get_account(self, account_id: str) -> dict:
        return _plain(self._request("GET", f"/accounts/{account_id}").json())

    def create_account(self, fields: dict) -> dict:
        return _plain(self._request(
            "POST", "/accounts", json=_wire(fields)).json())

    def update_account(self, account_id: str, fields: dict) -> dict:
        return _plain(self._request(
            "PATCH", f"/accounts/{account_id}", json=_wire(fields)).json())

    # -- contacts ------------------------------------------------------

    def list_contacts(self, **filters) -> list[dict]:
        """All contacts matching the filters, following pagination.

        Contact fields arrive under their plain names already
        (contact_id, account_id, name, title, email, phone,
        is_active), so no translation is needed.
        """
        params = {k: v for k, v in filters.items() if v not in (None, "")}
        contacts: list[dict] = []
        page = 1
        while True:
            payload = self._request(
                "GET", "/contacts",
                params={**params, "page": page,
                        "page_size": _PAGE_SIZE}).json()
            if isinstance(payload, list):
                batch, total = payload, None
            else:
                batch = next(
                    (payload[k] for k in ("items", "results", "data",
                                         "contacts")
                     if isinstance(payload.get(k), list)), [])
                total = payload.get("total")
            contacts.extend(batch)
            if len(batch) < _PAGE_SIZE:
                break
            if total is not None and len(contacts) >= total:
                break
            page += 1
        return contacts

    def get_contact(self, contact_id: str) -> dict:
        return self._request("GET", f"/contacts/{contact_id}").json()

    def create_contact(self, fields: dict) -> dict:
        return self._request("POST", "/contacts", json=fields).json()

    def update_contact(self, contact_id: str, fields: dict) -> dict:
        return self._request(
            "PATCH", f"/contacts/{contact_id}", json=fields).json()
