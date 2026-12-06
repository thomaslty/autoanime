"""acgsecrets.hk, the Schedule's third site: a server-rendered page per season (/bangumi/202610/), one block per show
with its Traditional Chinese and Japanese names, the 「10月2日起／每週五」 broadcast text, a cover, and links to bgm.tv and
syoboi. Saved into its own tables; a show with no bgm.tv link takes the Bangumi id of a saved show with its Japanese name."""
import html
import logging
import re
from dataclasses import dataclass
from datetime import date

import httpx
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AcgsecretsAnime, AcgsecretsSeason, AcgsecretsSeasonAnime
from app.services.bangumi import BangumiError
from app.services.http import client
from app.services.names import normalize
from app.services.site_lists import save_list, season_row

log = logging.getLogger(__name__)
BASE = "https://acgsecrets.hk"
COVER_HOST = "https://static.acgsecrets.hk/"
BLOCK = re.compile(r'<div[^>]*class="[^"]*\bacgs-anime-block\b')
SLOT = re.compile(r"(\d{1,2})月(\d{1,2})日起")


class AcgsecretsError(BangumiError):
    code = "acgsecrets_unreachable"


@dataclass
class Anime:
    id: int
    bangumi_subject_id: int | None
    syoboi_title_id: int | None
    name_zh: str
    name_ja: str
    premiere_date: date | None
    cover_path: str | None


def broadcast_date(text: str, year: int, month: int) -> date | None:
    """「10月2日起」 on the season's page, in the year that puts it nearest the season's start (a 12月 start on a 01 page
    is the year before)."""
    m = SLOT.search(text or "")
    if not m:
        return None
    start = date(year, month, 1)
    try:
        days = [date(y, int(m[1]), int(m[2])) for y in (year - 1, year, year + 1)]
    except ValueError:
        return None
    return min(days, key=lambda d: abs((d - start).days))


def _text(pattern: str, block: str) -> str | None:
    m = re.search(pattern, block, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m[1])).strip() if m else None


def parse(page: str, year: int, month: int) -> list[Anime]:
    starts = [m.start() for m in BLOCK.finditer(page)] + [len(page)]
    out = []
    for a, b in zip(starts, starts[1:]):
        block = page[a:b]
        aid = re.search(r'acgs-bangumi-anime-id="anime-(\d+)"', block)
        name_zh = _text(r'<h3 class="entity_localized_name">(.*?)</h3>', block)
        if not aid or not name_zh:
            continue
        bgm = re.search(r"bangumi\.tv/subject/(\d+)", block)
        tid = re.search(r"cal\.syoboi\.jp/tid/(\d+)", block)
        cover = re.search(r'acgs-img-data-url="' + re.escape(COVER_HOST) + r'([^"]+)"', block)
        out.append(Anime(id=int(aid[1]), bangumi_subject_id=int(bgm[1]) if bgm else None, syoboi_title_id=int(tid[1]) if tid else None,
                         name_zh=name_zh, name_ja=_text(r'entity_original_name">(.*?)</div>', block) or name_zh,
                         premiere_date=broadcast_date(_text(r'main_time">(.*?)</div>', block) or "", year, month),
                         cover_path=cover[1] if cover else None))
    return out


async def fetch(year: int, month: int) -> list[Anime]:
    try:
        r = await client().get(f"{BASE}/bangumi/{year}{month:02d}/")
        r.raise_for_status()
        shows = parse(r.text, year, month)
    except httpx.HTTPError as e:
        log.warning("acgsecrets did not answer for %d-%02d: %r", year, month, e)
        raise AcgsecretsError(str(e)) from e
    if not shows:
        log.warning("acgsecrets: no show on the %d-%02d page", year, month)
        raise AcgsecretsError(f"no show on {year}{month:02d}")
    return shows


async def sync(session: AsyncSession, key: str, known: dict[str, int]) -> int:
    """known: a saved show's normalized Japanese name → its Bangumi id, for the blocks with no bgm.tv link."""
    year, month = (int(p) for p in key.split("-"))
    shows = list({s.id: s for s in reversed(await fetch(year, month))}.values())[::-1]
    for s in shows:
        s.bangumi_subject_id = s.bangumi_subject_id or known.get(normalize(s.name_ja))
    stmt = insert(AcgsecretsAnime).values([s.__dict__ for s in shows])
    await session.execute(stmt.on_conflict_do_update(index_elements=[AcgsecretsAnime.id], set_={
        **{c: stmt.excluded[c] for c in ("bangumi_subject_id", "syoboi_title_id", "name_zh", "name_ja", "premiere_date", "cover_path")},
        "updated_time": func.now()}))
    season = await season_row(session, AcgsecretsSeason, year=year, month=month)
    await save_list(session, season, AcgsecretsSeasonAnime, "acgsecrets_season_id", "acgsecrets_anime_id", [s.id for s in shows])
    await session.commit()
    log.info("acgsecrets: %s saved, %d shows, %d with a Bangumi id", key, len(shows), sum(1 for s in shows if s.bangumi_subject_id))
    return len(shows)


async def season_count() -> int:
    """How many seasons /bangumi/list/ links to: the Settings test."""
    try:
        r = await client().get(f"{BASE}/bangumi/list/")
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise AcgsecretsError(str(e)) from e
    count = len(set(re.findall(r'href="(?:https://acgsecrets\.hk)?/bangumi/(\d{6})/"', r.text)))
    if not count:
        raise AcgsecretsError("no season on /bangumi/list/")
    return count
