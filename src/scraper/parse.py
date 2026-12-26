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
the wrong columns. Anything missing is left as None here and caught by
schema validation downstream - the parser never guesses.
"""

from __future__ import annotations

import re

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
            # <br> separates street from "City, ST ZIP" in the address.
            fields[label] = dd.get_text(separator="\n").strip()
    return fields


def _split_address(address_text: str) -> dict:
    """Split '1800 N Blanchard St\\nFindlay, OH 45840' into parts.

    Returns street/city/state/zip keys; anything that does not match the
    expected shape is left in the raw string with parsed parts as None,
    so validation can quarantine the record instead of storing a guess.
    """
    parts = {"street": None, "city": None, "state": None, "zip": None,
             "raw": address_text}
    lines = [ln.strip() for ln in address_text.split("\n") if ln.strip()]
    if len(lines) >= 2:
        parts["street"] = lines[0]
        m = re.match(r"^(?P<city>.+?),\s*(?P<state>[A-Za-z]{2})\s+"
                     r"(?P<zip>\d{5}(?:-\d{4})?)$", lines[-1])
        if m:
            parts.update(m.groupdict())
    return parts


def parse_detail_page(html: str, source_url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    fields = _detail_map(soup)
    address = _split_address(fields.get("Address", "") or "")
    slug = source_url.rstrip("/").rsplit("/", 1)[-1]
    return {
        "slug": slug,
        "name": h1.get_text(strip=True) if h1 else None,
        "street": address["street"],
        "city": address["city"],
        "state": address["state"],
        "zip": address["zip"],
        "address_raw": address["raw"],
        "care_offerings": fields.get("Care Offerings", []),
        "administrator": fields.get("Administrator"),
        "phone": fields.get("Phone"),
        "source_url": source_url,
    }
