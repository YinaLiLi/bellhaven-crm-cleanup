"""Shared fixtures: a live mock CRM server on an ephemeral port."""

import json
import sys
import threading
from pathlib import Path

import pytest
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from mock_crm import build_seed, create_app as create_mock_app  # noqa: E402
from src.crm.client import CRMClient  # noqa: E402


@pytest.fixture()
def mock_crm():
    """Yield (client, golden, seed_accounts) against a fresh mock CRM."""
    locations = json.loads(
        (ROOT / "data" / "locations_clean.json").read_text(encoding="utf-8"))
    accounts, golden, _seed_contacts = build_seed(locations)
    server = make_server("127.0.0.1", 0, create_mock_app(
        accounts=accounts, contacts=_seed_contacts))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = CRMClient(
        token="test-token",
        base_url=f"http://127.0.0.1:{server.server_port}/api/v1")
    yield client, golden, accounts
    server.shutdown()
    thread.join(timeout=5)
