"""The 新番表 wall: Bangumi's schedule with your status on each tile, and the TMDB match for 追蹤."""
import asyncio
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.library import _candidate, library_ids
from app.api.shapes import ApiError, hue_of, load_seasons, summary_json
from app.db import get_session
from app.models import Anime, AnimeSeason, BangumiSeason, BangumiSeasonSubject, BangumiSubject
from app.services import bangumi, images, tmdb
from app.services.finder import base_name
from app.services.names import normalize

router = APIRouter(prefix="/api/schedule")
STALE = timedelta(hours=6)
SEASON_KEY = re.compile(r"(\d{4})-(01|04|07|10)")
SEASON_NO = re.compile(r"第\s*([一二三四五六七八九十\d]+)\s*[季期]|Season\s*(\d+)|(\d+)(?:st|nd|rd|th)\s+Season", re.I)


def season_number_of(name: str) -> int:
    from app.services.titles import _cn
    m = SEASON_NO.search(name or "")
    if not m:
        return 1
    return _cn(m.group(1)) if m.group(1) else int(m.group(2) or m.group(3))


def _season_end(year: int, month: int) -> datetime:
    """The start of the next season: a season fetched before it, while it still ran, is fetched once more after."""
    year, month = (year + 1, month - 9) if month > 9 else (year, month + 3)
    return datetime(year, month, 1, tzinfo=timezone.utc)


async def entries_for(session: AsyncSession, key: str) -> list[bangumi.WallEntry]:
    """The season's shows from the database. Fetched from Bangumi the first time, again when older than 6 h while the
    season runs (or before the next one starts), and once after it ended. Bangumi down: the stored list, as it was."""
    year, month = (int(p) for p in key.split("-"))
    season = await session.scalar(select(BangumiSeason).where(BangumiSeason.year == year, BangumiSeason.month == month))
    now = datetime.now(timezone.utc)
    ends = _season_end(year, month)
    if season is None or (season.updated_time < ends and (now >= ends or now - season.updated_time > STALE)):
        try:
            entries = await bangumi.season_entries(key, date.today())
        except bangumi.BangumiError:
            if season is None:
                raise ApiError("bangumi_unreachable", 502)
        else:
            season = await _store(session, year, month, entries)
    rows = await session.scalars(select(BangumiSubject).join(BangumiSeasonSubject).where(
        BangumiSeasonSubject.bangumi_season_id == season.id).order_by(BangumiSeasonSubject.position))
    return [_wall_entry(s) for s in rows]


def _wall_entry(s: BangumiSubject) -> bangumi.WallEntry:
    return bangumi.WallEntry(bangumi_id=s.id, name_zh=s.name_zh, name_ja=s.name_ja, weekday=s.air_weekday,
                             premiere=s.premiere_date.isoformat() if s.premiere_date else None, cover_path=s.cover_path,
                             score=float(s.score) if s.score is not None else None)


def _date(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


async def _store(session: AsyncSession, year: int, month: int, entries: list[bangumi.WallEntry]) -> BangumiSeason:
    """Upsert every show and its place on the page, drop shows gone from the list, and mark the season fetched."""
    shows = list({e.bangumi_id: e for e in reversed(entries)}.values())[::-1]  # first place wins on a repeat
    await session.execute(insert(BangumiSeason).values(year=year, month=month).on_conflict_do_nothing())
    season = await session.scalar(select(BangumiSeason).where(BangumiSeason.year == year, BangumiSeason.month == month))
    if shows:
        rows = [{"id": e.bangumi_id, "name_zh": e.name_zh, "name_ja": e.name_ja, "air_weekday": e.weekday,
                 "premiere_date": _date(e.premiere), "score": e.score, "cover_path": e.cover_path} for e in shows]
        stmt = insert(BangumiSubject).values(rows)
        await session.execute(stmt.on_conflict_do_update(index_elements=[BangumiSubject.id], set_={
            **{c: stmt.excluded[c] for c in ("name_zh", "name_ja", "air_weekday", "premiere_date", "score", "cover_path")},
            "updated_time": func.now()}))
        links = insert(BangumiSeasonSubject).values([
            {"bangumi_season_id": season.id, "bangumi_subject_id": e.bangumi_id, "position": n} for n, e in enumerate(shows, 1)])
        await session.execute(links.on_conflict_do_update(
            index_elements=[BangumiSeasonSubject.bangumi_season_id, BangumiSeasonSubject.bangumi_subject_id],
            set_={"position": links.excluded.position, "updated_time": func.now()}))
    await session.execute(delete(BangumiSeasonSubject).where(
        BangumiSeasonSubject.bangumi_season_id == season.id,
        BangumiSeasonSubject.bangumi_subject_id.not_in([e.bangumi_id for e in shows])))
    season.updated_time = func.now()
    await session.commit()
    await session.refresh(season)
    return season


@router.get("/seasons")
async def list_schedule_seasons():
    return bangumi.season_index(date.today())


@router.get("/{key}")
async def get_schedule_wall(key: str, session: AsyncSession = Depends(get_session)):
    if not SEASON_KEY.fullmatch(key):
        raise ApiError("not_found", 404)
    entries = await entries_for(session, key)
    animes = (await session.scalars(select(Anime))).all()
    seasons = (await session.scalars(select(AnimeSeason))).all()
    by_bangumi = {s.bangumi_subject_id: s for s in seasons if s.bangumi_subject_id}
    names = {}
    for a in animes:
        for n in (a.name_zh, a.name_original):
            if n:
                names[normalize(base_name(n))] = a
    out, matched = [], {}
    for e in entries:
        season = by_bangumi.get(e.bangumi_id)
        anime = None
        if season:
            anime = next((a for a in animes if a.id == season.anime_id), None)
        else:
            anime = names.get(normalize(base_name(e.name_zh))) or names.get(normalize(base_name(e.name_ja)))
            if anime:
                wanted = season_number_of(e.name_zh) if season_number_of(e.name_zh) > 1 else season_number_of(e.name_ja)
                season = next((s for s in seasons if s.anime_id == anime.id and s.season_number == wanted), None)
                if season is None:
                    anime = None
        if anime and season:
            matched[e.bangumi_id] = (anime, season)
        out.append(e)
    data = await load_seasons(session, [s.id for _, s in matched.values()])
    rows = []
    today = date.today()
    for e in out:
        status = {"tracked": False}
        if e.bangumi_id in matched:
            anime, season = matched[e.bangumi_id]
            d = data[season.id]
            s = summary_json(d)
            aired = [x for x in d.episodes if x.anime_episode_state_code != "not_aired"]
            last = aired[-1] if aired else None
            new = bool(last and last.anime_episode_state_code == "in_library" and last.air_date and (today - last.air_date).days < 7)
            status = {"tracked": True, "animeId": anime.id, "owned": s["owned"], "aired": s["aired"], "total": s["total"],
                      "downloading": s["downloading"], "attention": s["attention"], "newThisWeek": new}
        rows.append({"bangumiId": e.bangumi_id, "animeId": status.get("animeId"), "nameZh": e.name_zh, "nameJa": e.name_ja,
                     "weekday": e.weekday, "time": None, "premiere": e.premiere, "tags": [], "total": None,
                     "hue": hue_of(e.bangumi_id), "posterUrl": images.cover_src(e.cover_path), "score": e.score, "status": status})
    season_meta = next((s for s in bangumi.season_index(today) if s["key"] == key), None)
    if season_meta is None:
        y, m = (int(p) for p in key.split("-"))
        season_meta = {"key": key, "year": y, "month": m, "quarter": bangumi.QUARTER.get(m, "winter")}
    return {"season": season_meta, "entries": rows,
            "counts": {"total": len(rows), "tracked": sum(1 for r in rows if r["status"]["tracked"])}}


@router.post("/entries/{bangumi_id}/match")
async def match_schedule_entry(bangumi_id: int, session: AsyncSession = Depends(get_session)):
    subject = await session.get(BangumiSubject, bangumi_id)
    if subject is None:
        raise ApiError("not_found", 404)
    entry = _wall_entry(subject)
    wanted = max(season_number_of(entry.name_zh), season_number_of(entry.name_ja))
    try:
        results = []
        for q in (base_name(entry.name_zh), base_name(entry.name_ja)):
            if q:
                results = [r for r in await tmdb.search(q) if r.animation] or results
            if results:
                break
        ids = await library_ids(session)
        candidates = list(await asyncio.gather(*(_candidate(s, ids) for s in results[:3])))
    except tmdb.TmdbError:
        raise ApiError("tmdb_unreachable", 502)
    premiere = date.fromisoformat(entry.premiere) if entry.premiere else None
    for c in candidates:
        numbers = [s["number"] for s in c["seasons"]]
        by_date = None
        if premiere:
            dated = [(abs((date.fromisoformat(s["airDate"]) - premiere).days), s["number"]) for s in c["seasons"] if s["airDate"]]
            by_date = min(dated)[1] if dated and min(dated)[0] <= 21 else None
        c["suggestedSeason"] = by_date or (wanted if wanted in numbers else (numbers[-1] if numbers else 1))
        close = premiere and any(s["airDate"] and abs((date.fromisoformat(s["airDate"]) - premiere).days) <= 21 for s in c["seasons"])
        same_name = normalize(base_name(c["nameZh"])) == normalize(base_name(entry.name_zh)) or normalize(c["nameOriginal"]) == normalize(base_name(entry.name_ja))
        c["confidence"] = "high" if close and same_name else "medium" if close or same_name else "low"
    candidates.sort(key=lambda c: {"high": 0, "medium": 1, "low": 2}[c["confidence"]])
    return {"entry": {"bangumiId": entry.bangumi_id, "nameZh": entry.name_zh, "nameJa": entry.name_ja, "weekday": entry.weekday,
                      "premiere": entry.premiere, "hue": hue_of(entry.bangumi_id), "posterUrl": images.cover_src(entry.cover_path), "tags": []},
            "candidates": candidates}
