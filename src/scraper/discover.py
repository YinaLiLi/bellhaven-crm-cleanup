"""URL discovery: walk the /communities listing pages and collect the
detail-page URL of every community.

The site has no sitemap.xml (checked: it returns 404), so the listing
pages are the discovery source. The listing paginates as
/communities?page=2, ?page=3, ... We follow pages until one yields no
new detail links, which is the natural end condition and stays correct
if the number of communities grows.
"""

from __future__ import annotations

from bs4 import BeautifulSoup

from . import config
from .fetch import Fetcher


def _detail_links(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for a in soup.select(".card h3 a[href]"):
        href = a["href"]
        if href.startswith("/communities/"):
            links.append(config.BASE_URL + href)
    return links


def discover_detail_urls(fetcher: Fetcher) -> list[str]:
    """Return the sorted, de-duplicated list of community detail URLs."""
    seen: list[str] = []
    seen_set: set[str] = set()
    page = 1
    while True:
        url = (f"{config.BASE_URL}{config.LISTING_PATH}" if page == 1
               else f"{config.BASE_URL}{config.LISTING_PATH}?page={page}")
        result = fetcher.get(url)
        new_links = [u for u in _detail_links(result.html) if u not in seen_set]
        if not new_links:
            break  # a page with nothing new = end of the listing
        for u in new_links:
            seen.append(u)
            seen_set.add(u)
        page += 1
        fetcher.pause()
    return sorted(seen)
