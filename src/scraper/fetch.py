"""HTTP fetching with retries, politeness, and raw-page archiving.

Design rules (from standard scraper practice):
- One shared Session (connection reuse, one place to set headers).
- Retry only transient failures: 429, 5xx, timeouts, connection errors.
  Honor the Retry-After header when the server sends one.
  Never retry 403/404 - those are answers, not glitches.
- Every fetched page is saved verbatim (a "snapshot") before parsing,
  so a parser bug can be fixed later by re-parsing offline and every
  output record can be traced back to the exact bytes it came from.
"""

from __future__ import annotations

import hashlib
import random
import time
from dataclasses import dataclass, field
from pathlib import Path

import requests

from . import config


@dataclass
class FetchResult:
    url: str
    status: int
    html: str
    snapshot_path: Path
    content_hash: str


@dataclass
class Fetcher:
    snapshot_dir: Path
    session: requests.Session = field(default_factory=requests.Session)
    manifest: list = field(default_factory=list)

    def __post_init__(self):
        self.session.headers.update({"User-Agent": config.USER_AGENT})
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)

    def get(self, url: str) -> FetchResult:
        """Fetch one URL with status-aware retries; archive the raw HTML."""
        last_exc = None
        for attempt in range(config.MAX_RETRIES + 1):
            try:
                resp = self.session.get(url, timeout=config.REQUEST_TIMEOUT_SECONDS)
            except requests.RequestException as exc:  # timeout, DNS, conn reset
                last_exc = exc
                self._sleep_before_retry(attempt, None)
                continue

            if resp.status_code == 200:
                return self._archive(url, resp)
            if resp.status_code in (429, 500, 502, 503, 504):
                self._sleep_before_retry(attempt, resp.headers.get("Retry-After"))
                continue
            # 403/404/anything else: a definitive answer - do not retry.
            resp.raise_for_status()

        raise RuntimeError(f"Failed to fetch {url} after retries: {last_exc}")

    def _sleep_before_retry(self, attempt: int, retry_after: str | None):
        if attempt >= config.MAX_RETRIES:
            return
        if retry_after and retry_after.isdigit():
            delay = int(retry_after)
        else:
            delay = config.RETRY_BACKOFF_SECONDS * (2 ** attempt)
        time.sleep(delay + random.uniform(0, 0.3))  # jitter avoids lockstep

    def _archive(self, url: str, resp: requests.Response) -> FetchResult:
        html = resp.text
        digest = hashlib.sha256(html.encode("utf-8")).hexdigest()
        name = url.rstrip("/").rsplit("/", 1)[-1] or "index"
        path = self.snapshot_dir / f"{name}.html"
        path.write_text(html, encoding="utf-8")
        self.manifest.append(
            {"url": url, "status": resp.status_code,
             "sha256": digest, "snapshot": str(path.name)}
        )
        return FetchResult(url=url, status=resp.status_code, html=html,
                           snapshot_path=path, content_hash=digest)

    def pause(self):
        """Politeness delay between requests."""
        time.sleep(config.REQUEST_DELAY_SECONDS)
