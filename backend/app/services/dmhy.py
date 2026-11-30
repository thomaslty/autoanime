"""dmhy RSS: fetch a feed and read its items. A failure raises FeedError with the HTTP status when there is one."""
import base64
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime

import httpx

from app.services.http import client

RSS_BASE = "https://share.dmhy.org/topics/rss/rss.xml"


class FeedError(Exception):
    def __init__(self, code: str, http_status: int | None = None, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.http_status = http_status


@dataclass
class FeedItem:
    title: str
    info_hash: str
    magnet: str
    published: datetime
    size_bytes: int | None
    link: str


def search_url(keyword: str, team_id: int | None = None) -> str:
    q = urllib.parse.quote_plus(keyword.strip())
    url = f"{RSS_BASE}?keyword={q}"
    if team_id:
        url += f"&sort_id=0&team_id={team_id}&order=date-desc"
    return url


def info_hash_of(magnet: str) -> str | None:
    m = re.search(r"urn:btih:([0-9a-fA-F]{40}|[A-Za-z2-7]{32})(?![0-9A-Za-z])", magnet or "")
    if not m:
        return None
    value = m.group(1)
    if len(value) == 32:
        return base64.b32decode(value.upper()).hex()
    return value.lower()


SIZE = re.compile(r"File size\s*:\s*([\d.\s]+)\s*(GiB|MiB|KiB|GB|MB)", re.I)
UNIT = {"gib": 1024**3, "gb": 1024**3, "mib": 1024**2, "mb": 1024**2, "kib": 1024, "kb": 1024}


def parse_feed(xml_text: str) -> list[FeedItem]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        raise FeedError("feed_unreachable", message=f"not an RSS document: {e}") from e
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        enclosure = it.find("enclosure")
        magnet = enclosure.get("url", "") if enclosure is not None else ""
        if not magnet.startswith("magnet:"):
            magnet = next((l.text for l in it.iter("link") if l.text and l.text.startswith("magnet:")), magnet)
        info_hash = info_hash_of(magnet)
        if not title or not info_hash:
            continue
        size = None
        m = SIZE.search(it.findtext("description") or "")
        if m:
            size = int(float(m.group(1).replace(" ", "")) * UNIT[m.group(2).lower()])
        pub = it.findtext("pubDate")
        items.append(FeedItem(title=title, info_hash=info_hash, magnet=magnet,
                              published=parsedate_to_datetime(pub) if pub else datetime.now().astimezone(),
                              size_bytes=size, link=(it.findtext("link") or "").strip()))
    return items


async def fetch(url: str) -> list[FeedItem]:
    try:
        r = await client().get(url)
    except httpx.HTTPError as e:
        raise FeedError("feed_unreachable", message=str(e)) from e
    if r.status_code >= 400:
        raise FeedError("feed_http_error", http_status=r.status_code)
    return parse_feed(r.text)
