"""dmhy RSS: fetch a feed and read its items. A failure raises FeedError with the HTTP status when there is one.
A topic page (share.dmhy.org/topics/view/<id>_….html): its title, magnet and file list, for a Backfill."""
import base64
import html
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
    category: str | None = None   # dmhy's category, like 動畫 or 季度全集


def search_url(keyword: str, team_id: int | None = None, sort_id: int | None = None) -> str:
    """sort_id: one dmhy category only, like 31 for 季度全集."""
    q = urllib.parse.quote_plus(keyword.strip())
    url = f"{RSS_BASE}?keyword={q}"
    if team_id:
        url += f"&sort_id=0&team_id={team_id}&order=date-desc"
    elif sort_id:
        url += f"&sort_id={sort_id}"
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
                              size_bytes=size, link=(it.findtext("link") or "").strip(),
                              category=(it.findtext("category") or "").strip() or None))
    return items


async def fetch(url: str) -> list[FeedItem]:
    try:
        r = await client().get(url)
    except httpx.HTTPError as e:
        raise FeedError("feed_unreachable", message=str(e)) from e
    if r.status_code >= 400:
        raise FeedError("feed_http_error", http_status=r.status_code)
    return parse_feed(r.text)


# --- topic pages ---------------------------------------------------------------------

TOPIC = re.compile(r"^https?://(?:share\.)?dmhy\.org/topics/view/(\d+)[^\s]*$", re.I)
FILE_SIZE = re.compile(r"([\d.]+)\s*(GB|MB|KB|Bytes?|B)$", re.I)
FILE_UNIT = {"gb": 1024**3, "mb": 1024**2, "kb": 1024, "b": 1, "byte": 1, "bytes": 1}


@dataclass
class Topic:
    url: str
    title: str
    magnet: str
    info_hash: str
    files: list[tuple[str, int]]   # (path, size in bytes) as the page lists them


def is_topic(url: str) -> bool:
    return bool(TOPIC.match((url or "").strip()))


def parse_topic(page: str, url: str = "") -> Topic | None:
    """None when the page holds no magnet (a deleted topic shows a page without one)."""
    m = re.search(r'<div class="topic-title[^"]*">\s*<h3>(.*?)</h3>', page, re.S)
    title = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
    magnet = next((html.unescape(x) for x in re.findall(r'id="magnet2"[^>]*href="([^"]+)"', page)), None) \
        or next((html.unescape(x) for x in re.findall(r'id="a_magnet"[^>]*href="([^"]+)"', page)), None)
    info_hash = info_hash_of(magnet or "")
    if not info_hash or not title:
        return None
    files = []
    listing = page[page.find('class="file_list"'):] if 'class="file_list"' in page else ""
    for li in re.findall(r"<li>(.*?)</li>", listing[:listing.find("</ul>")] if "</ul>" in listing else listing, re.S):
        size_m = re.search(r'<span class="bt_file_size">([^<]*)</span>', li)
        path = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r'<span class="bt_file_size">.*?</span>', "", li, flags=re.S))).strip()
        size = 0
        if size_m and (sm := FILE_SIZE.search(size_m.group(1).strip())):
            size = int(float(sm.group(1)) * FILE_UNIT[sm.group(2).lower()])
        if path:
            files.append((path, size))
    return Topic(url=url, title=title, magnet=magnet, info_hash=info_hash, files=files)


async def fetch_topic(url: str) -> Topic:
    """FeedError dmhy_unreachable when dmhy does not answer, collection_unreadable when the page has no torrent."""
    try:
        r = await client().get(url)
    except httpx.HTTPError as e:
        raise FeedError("dmhy_unreachable", message=type(e).__name__) from e
    if r.status_code == 404:
        raise FeedError("collection_unreadable", http_status=404)
    if r.status_code >= 400:
        raise FeedError("dmhy_unreachable", http_status=r.status_code)
    topic = parse_topic(r.text, url)
    if topic is None:
        raise FeedError("collection_unreadable")
    return topic
