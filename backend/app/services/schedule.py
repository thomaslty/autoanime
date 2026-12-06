"""The Schedule's four sites, in this order: bgm.tv, bangumi-data, acgsecrets, syoboi. A sync writes only into the tables
of the site that answered; the page reads all four sets and takes each field of a show from the highest site that has it,
by Bangumi id, each time it is read."""
import logging
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import NamedTuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (AcgsecretsAnime, AcgsecretsSeason, AcgsecretsSeasonAnime, BangumiDataItem, BangumiDataSeason,
                        BangumiDataSeasonItem, BangumiSeason, BangumiSeasonSubject, BangumiSubject, SyoboiQuarter,
                        SyoboiQuarterTitle, SyoboiTitle)
from app.services import acgsecrets, bangumi, bangumi_data, images, syoboi
from app.services.bangumi import BangumiError
from app.services.names import normalize

log = logging.getLogger(__name__)
SITES = ("bgm_tv", "bangumi_data", "acgsecrets", "syoboi")
STALE = timedelta(hours=6)
KANA = re.compile(r"[\u3040-\u30ff]")
# Each site's season table, order table and its season column, show table, and the show's Bangumi id.
TABLES = {
    "bgm_tv": (BangumiSeason, BangumiSeasonSubject, BangumiSeasonSubject.bangumi_season_id, BangumiSubject, BangumiSubject.id),
    "bangumi_data": (BangumiDataSeason, BangumiDataSeasonItem, BangumiDataSeasonItem.bangumi_data_season_id, BangumiDataItem,
                     BangumiDataItem.bangumi_subject_id),
    "acgsecrets": (AcgsecretsSeason, AcgsecretsSeasonAnime, AcgsecretsSeasonAnime.acgsecrets_season_id, AcgsecretsAnime,
                   AcgsecretsAnime.bangumi_subject_id),
    "syoboi": (SyoboiQuarter, SyoboiQuarterTitle, SyoboiQuarterTitle.syoboi_quarter_id, SyoboiTitle, SyoboiTitle.bangumi_subject_id),
}


class ScheduleUnreachable(BangumiError):
    """No site in the list answered."""
    code = "schedule_unreachable"


@dataclass
class SyncResult:
    site: str
    shows: int
    tried: list[dict]


@dataclass
class Show:
    bangumi_id: int
    name_zh: str
    name_ja: str
    weekday: int | None
    premiere: str | None
    poster_url: str | None
    score: float | None
    site: str  # the site the Chinese name came from


class Row(NamedTuple):
    name_zh: str | None
    name_ja: str
    weekday: int | None
    premiere: date | None
    poster_url: str | None
    score: float | None


def season_end(year: int, month: int) -> datetime:
    """The start of the next season: a season fetched before it, while it still ran, is fetched once more after."""
    year, month = (year + 1, month - 9) if month > 9 else (year, month + 3)
    return datetime(year, month, 1, tzinfo=timezone.utc)


def _period(site: str, key: str) -> dict:
    year, month = (int(p) for p in key.split("-"))
    return {"year": year, "quarter": (month - 1) // 3 + 1} if site == "syoboi" else {"year": year, "month": month}


async def _season(session: AsyncSession, site: str, key: str):
    return await session.scalar(select(TABLES[site][0]).filter_by(**_period(site, key)))


async def fresh(session: AsyncSession, site: str, key: str) -> bool:
    """The site's saved list for the season is under 6 h old while the season runs, or was saved after it ended."""
    season = await _season(session, site, key)
    if season is None:
        return False
    year, month = (int(p) for p in key.split("-"))
    ends, now = season_end(year, month), datetime.now(timezone.utc)
    return season.updated_time >= ends or (now < ends and now - season.updated_time <= STALE)


async def known_names(session: AsyncSession) -> dict[str, int]:
    """Every saved show's normalized Japanese name → its Bangumi id; bgm.tv's wins, then bangumi-data's, then acgsecrets'."""
    known = {}
    for site in reversed(SITES):
        show, bid = TABLES[site][3:]
        for name, i in await session.execute(select(show.name_ja, bid).where(bid.is_not(None))):
            if normalize(name):
                known[normalize(name)] = i
    return known


async def _sync_site(session: AsyncSession, site: str, key: str) -> int:
    if site == "bgm_tv":
        return await bangumi.sync(session, key)
    if site == "bangumi_data":
        return await bangumi_data.sync(session, key)
    known = await known_names(session)
    if site == "acgsecrets":
        return await acgsecrets.sync(session, key, known)
    return await syoboi.sync(session, key, known)


async def _saved_count(session: AsyncSession, site: str, key: str) -> int:
    _, link, season_column, _, _ = TABLES[site]
    season = await _season(session, site, key)
    return await session.scalar(select(func.count()).select_from(link).where(season_column == season.id))


async def sync_season(session: AsyncSession, key: str, site: str | None = None, force: bool = False) -> SyncResult:
    """One site: only that site, or its error. The list (site None): each site in order until one answers; without force,
    a site whose own saved list is still fresh counts as an answer and is not downloaded again."""
    if site:
        try:
            return SyncResult(site, await _sync_site(session, site, key), [{"site": site, "ok": True}])
        except BangumiError as e:
            await session.rollback()
            log.warning("schedule %s: %s did not answer: %r", key, site, e)
            raise
    tried = []
    for s in SITES:
        if not force and await fresh(session, s, key):
            tried.append({"site": s, "ok": True})
            return SyncResult(s, await _saved_count(session, s, key), tried)
        try:
            shows = await _sync_site(session, s, key)
        except BangumiError as e:
            await session.rollback()
            log.warning("schedule %s: %s did not answer, trying the next site: %r", key, s, e)
            tried.append({"site": s, "ok": False})
            continue
        tried.append({"site": s, "ok": True})
        log.info("schedule %s: %s answered, %d shows", key, s, shows)
        return SyncResult(s, shows, tried)
    log.error("schedule %s: no site answered", key)
    raise ScheduleUnreachable(key)


async def _season_ids(session: AsyncSession, site: str, key: str) -> list[int]:
    """The Bangumi ids on the site's saved list for the season, in its order; a show with no Bangumi id is left off."""
    season = await _season(session, site, key)
    if season is None:
        return []
    _, link, season_column, _, bid = TABLES[site]
    rows = await session.scalars(select(bid).join(link).where(season_column == season.id, bid.is_not(None)).order_by(link.position))
    return list(rows)


def _weekday(day: date | None) -> int | None:
    return day.isoweekday() if day else None


async def _rows(session: AsyncSession, site: str, ids: list[int]) -> dict[int, Row]:
    """Each site's saved row for these Bangumi ids, from any season it was saved in (the last saved wins)."""
    show, bid = TABLES[site][3:]
    found = await session.scalars(select(show).where(bid.in_(ids)).order_by(show.updated_time))
    out = {}
    for r in found:
        if site == "bgm_tv":
            out[r.id] = Row(r.name_zh, r.name_ja, r.air_weekday, r.premiere_date, images.cover_src(r.cover_path),
                            float(r.score) if r.score is not None else None)
        elif site == "bangumi_data":
            day = bangumi_data.japan_date(r.begin_time)
            out[r.bangumi_subject_id] = Row(r.name_zh, r.name_ja, _weekday(day), day, None, None)
        elif site == "acgsecrets":
            out[r.bangumi_subject_id] = Row(r.name_zh, r.name_ja, _weekday(r.premiere_date), r.premiere_date,
                                            images.acgsecrets_cover_src(r.cover_path), None)
        else:
            out[r.bangumi_subject_id] = Row(None, r.name_ja, _weekday(r.premiere_date), r.premiere_date, None, None)
    return out


def _mix(bangumi_id: int, rows: dict[str, dict[int, Row]]) -> Show | None:
    have = [(s, rows[s][bangumi_id]) for s in SITES if bangumi_id in rows[s]]
    if not have:
        return None

    def first(field: str):
        return next((getattr(r, field) for _, r in have if getattr(r, field) not in (None, "")), None)

    # bgm.tv fills a show with no Chinese name with its Japanese one: a name with kana is not a Chinese name.
    named = [(s, r.name_zh) for s, r in have if r.name_zh and not KANA.search(r.name_zh)]
    named = named or [(s, r.name_zh) for s, r in have if r.name_zh] or [(have[0][0], first("name_ja") or "")]
    premiere = first("premiere")
    return Show(bangumi_id=bangumi_id, name_zh=named[0][1], name_ja=first("name_ja") or "", weekday=first("weekday"),
                premiere=premiere.isoformat() if premiere else None, poster_url=first("poster_url"), score=first("score"),
                site=named[0][0])


async def wall(session: AsyncSession, key: str) -> list[Show] | None:
    """The season's shows: every show any site listed for it, bgm.tv's order first, each field from the highest site
    that has it. None when no site has the season saved."""
    if not [s for s in SITES if await _season(session, s, key) is not None]:
        return None
    ids = list(dict.fromkeys([i for s in SITES for i in await _season_ids(session, s, key)]))
    rows = {s: await _rows(session, s, ids) for s in SITES}
    return [m for i in ids if (m := _mix(i, rows))]


async def show(session: AsyncSession, bangumi_id: int) -> Show | None:
    """One show, mixed the same way, for Track's TMDB match."""
    return _mix(bangumi_id, {s: await _rows(session, s, [bangumi_id]) for s in SITES})


async def probe(site: str) -> dict:
    """The Settings test: one read of the site, nothing saved. Raises the site's own error."""
    start = time.monotonic()
    if site == "bgm_tv":
        count = len(await bangumi.calendar())
    elif site == "bangumi_data":
        count = len((await bangumi_data.fetch())["items"])
    elif site == "acgsecrets":
        count = await acgsecrets.season_count()
    else:
        count = await syoboi.title_count(bangumi.season_key(date.today()))
    return {"site": site, "latencyMs": round((time.monotonic() - start) * 1000), "count": count}
