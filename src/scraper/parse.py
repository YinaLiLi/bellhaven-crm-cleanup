"""Parsing of one community detail page into a raw record.

The detail page is server-rendered HTML with a stable structure:

    <h1>Community Name</h1>
    <dl class="detail">
      <dt>Address</dt>       <dd>1800 N Blanchard St<br>Findlay, OH 45840</dd>
      <dt>Care Offerings</dt><dd><span class="badge">Assisted Living</span>...</dd>
      <dt>Administrator</dt> <dd>Sam Pruitt</dd>
      <dt>Phone</dt>         <dd>(231) 533-2969</dd>
    </dl>

Parsing reads the <dt>/<dd> pairs by label rather than by position, so
an extra field or a reordered page does not silently shift values into
the wrong columns.

The scraper preserves the page exactly as it presents it. The Address
block is stored whole, as one text, exactly as printed - splitting it
into street/city/state/ZIP is a format decision and belongs to the
preparation step inside matching (src/matching/prepare.py), never to
the scraper. Anything missing
is left as None here and caught by schema validation downstream - the
parser never guesses.
"""

from __future__ import annotations

from bs4 import BeautifulSoup


def _detail_map(soup: BeautifulSoup) -> dict[str, object]:
    """Map each <dt> label to its <dd> content (text or badge list)."""
    fields: dict[str, object] = {}
    dl = soup.select_one("dl.detail")
    if dl is None:
        return fields
    for dt in dl.find_all("dt"):
        dd = dt.find_next_sibling("dd")
        if dd is None:
            continue
        label = dt.get_text(strip=True)
        badges = [b.get_text(strip=True) for b in dd.select(".badge")]
        if badges:
            fields[label] = badges
        else:
            # <br> separates the lines of a block (e.g. street /
            # "City, ST ZIP"); the block is kept whole, lines intact.
            fields[label] = dd.get_text(separator="\n").strip()
    return fields


def parse_detail_page(html: str, source_url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    fields = _detail_map(soup)
    slug = source_url.rstrip("/").rsplit("/", 1)[-1]
    return {
        "slug": slug,
        "name": h1.get_text(strip=True) if h1 else None,
        "address": fields.get("Address"),
        "care_offerings": fields.get("Care Offerings", []),
        "administrator": fields.get("Administrator"),
        "phone": fields.get("Phone"),
        "source_url": source_url,
    }
