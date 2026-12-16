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

from app.models import (AcgsecretsAnime, AcgsecretsSeason, AcgsecretsSeasonAnime, AnimeEpisode, AnimeSeason, AnimeTvdbSeason,
                        BangumiDataItem, BangumiDataSeason, BangumiDataSeasonItem, BangumiSeason, BangumiSeasonSubject, BangumiSubject,
                        SyoboiQuarter, SyoboiQuarterTitle, SyoboiTitle)
from app.services import acgsecrets, bangumi, bangumi_data, images, syoboi
from app.services.bangumi import BangumiError
from app.services.finder import base_name
from app.services.names import normalize
from app.services.titles import _cn

log = logging.getLogger(__name__)
SITES = ("bgm_tv", "bangumi_data", "acgsecrets", "syoboi")
STALE = timedelta(hours=6)
KANA = re.compile(r"[\u3040-\u30ff]")
SEASON_NO = re.compile(r"第\s*([一二三四五六七八九十\d]+)\s*[季期]|Season\s*(\d+)|(\d+)(?:st|nd|rd|th)\s+Season", re.I)
SEASON_WORD = re.compile(r"\s*(第\s*[一二三四五六七八九十\d]+\s*[季期]|Season\s*\d+|\d+(?:st|nd|rd|th)\s+Season|S\d{1,2}(?!\w))\s*", re.I)
NEAR = timedelta(days=45)  # how far a saved show's premiere may be from a season's first episode to be that season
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


def season_number_of(name: str) -> int:
    m = SEASON_NO.search(name or "")
    if not m:
        return 1
    return _cn(m.group(1)) if m.group(1) else int(m.group(2) or m.group(3))


def names_of(title: str) -> list[str]:
    """The show's name in a tile's title, normalized: without its season words, wherever they stand, and the part before
    them, so `Re：從零開始的異世界生活 第四季 喪失篇` is found as `Re：從零開始的異世界生活`."""
    m = SEASON_WORD.search(title or "")
    found = [base_name(title), *([f"{title[:m.start()]} {title[m.end():]}", title[:m.start()]] if m else [])]
    return [n for n in dict.fromkeys(normalize(x) for x in found) if n]


def season_for(name_zh: str, name_ja: str, premiere: date | None, spans: dict[int, tuple[date | None, date | None]]) -> int:
    """Which of the show's seasons a tile is. `spans`: TheTVDB's seasons, each with its first and last known air date. The
    title's number when TheTVDB has that season; else the season the premiere falls in, give or take 45 days; else the
    title's number."""
    number = max(season_number_of(name_zh), season_number_of(name_ja))
    if number > 1 and number in spans or premiere is None:
        return number
    near = [(abs((premiere - first).days), n) for n, (first, last) in spans.items()
            if first and first - NEAR <= premiere <= max(last or first, first + NEAR)]
    return min(near)[1] if near else number


async def tmdb_ids(session: AsyncSession, bangumi_ids: list[int]) -> dict[int, int]:
    """Bangumi id → TMDB id, from bangumi-data, whichever site listed the tile."""
    return dict((await session.execute(select(BangumiDataItem.bangumi_subject_id, BangumiDataItem.tmdb_id).where(
        BangumiDataItem.bangumi_subject_id.in_(bangumi_ids), BangumiDataItem.tmdb_id.is_not(None)))).all())


async def seasons_of_shows(session: AsyncSession) -> tuple[dict[int, dict[int, tuple[date | None, date | None]]], dict[int, list[int]]]:
    """For every show: its seasons' first and last known air dates, tracked or not, and its seasons with a file (specials
    are left out of both)."""
    spans: dict[int, dict[int, tuple[date | None, date | None]]] = {}
    owned: dict[int, list[int]] = {}
    for t in (await session.scalars(select(AnimeTvdbSeason))).all():
        spans.setdefault(t.anime_id, {})[t.season_number] = (t.first_air_date, None)
    files = func.count().filter(AnimeEpisode.anime_episode_state_code == "in_library")
    for anime_id, n, first, last, have in await session.execute(
            select(AnimeSeason.anime_id, AnimeSeason.season_number, func.min(AnimeEpisode.air_date), func.max(AnimeEpisode.air_date), files)
            .join(AnimeEpisode).where(AnimeSeason.season_number > 0).group_by(AnimeSeason.anime_id, AnimeSeason.season_number)
            .order_by(AnimeSeason.season_number)):
        listed = spans.setdefault(anime_id, {}).get(n, (None, None))[0]
        spans[anime_id][n] = (listed or first, last)
        if have:
            owned.setdefault(anime_id, []).append(n)
    return spans, owned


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
        names = select(show.name_ja, bid).where(bid.is_not(None))
        if site == "bangumi_data":  # it holds every show ever made: only the seasons you opened, so an old one never lends its id
            names = names.where(show.id.in_(select(BangumiDataSeasonItem.bangumi_data_item_id)))
        for name, i in await session.execute(names):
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


async def _find_by_name(session: AsyncSession, anime, number: int, premiere: date) -> int | None:
    """A saved show whose name, without its season words, is the anime's and whose season number is this season's; the
    one that premiered nearest the season's first episode, within 45 days."""
    names = {normalize(base_name(n)) for n in (anime.name_zh, anime.name_original) if n}
    found = []
    for site in SITES:
        show_model, bid = TABLES[site][3:]
        if site == "bangumi_data":
            start = datetime.combine(premiere - NEAR, datetime.min.time(), bangumi_data.JAPAN)
            rows = await session.execute(select(bid, show_model.name_zh, show_model.name_ja, show_model.begin_time).where(
                bid.is_not(None), show_model.begin_time.between(start, start + 2 * NEAR)))
            rows = [(i, zh, ja, bangumi_data.japan_date(t)) for i, zh, ja, t in rows]
        else:
            zh = show_model.name_ja if site == "syoboi" else show_model.name_zh  # syoboi has only the Japanese name
            rows = await session.execute(select(bid, zh, show_model.name_ja, show_model.premiere_date).where(
                bid.is_not(None), show_model.premiere_date.between(premiere - NEAR, premiere + NEAR)))
        for i, zh, ja, day in rows:
            if any(n and normalize(base_name(n)) in names and season_number_of(n) == number for n in (zh, ja)):
                found.append((abs((day - premiere).days), SITES.index(site), i))
    return min(found)[2] if found else None


async def show_line(session: AsyncSession, anime, season, premiere: date | None) -> dict | None:
    """The anime page's schedule line for a season: the tile it was added as, else a show found by name and season number;
    then the mixed show's name, weekday and premiere, and the site its name came from."""
    linked = await session.scalar(select(AnimeTvdbSeason.bangumi_subject_id).where(
        AnimeTvdbSeason.anime_id == season.anime_id, AnimeTvdbSeason.season_number == season.season_number))
    bangumi_id = linked or (await _find_by_name(session, anime, season.season_number, premiere) if premiere else None)
    s = await show(session, bangumi_id) if bangumi_id else None
    return {"nameZh": s.name_zh, "weekday": s.weekday, "premiere": s.premiere, "site": s.site} if s else None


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
