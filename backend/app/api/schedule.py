"""The 新番表 wall: the season's shows from bgm.tv, bangumi-data, acgsecrets and syoboi, each field from the highest site
that has it, with your status on each tile; Sync by hand; and the TMDB match for 追蹤."""
import asyncio
import re
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.library import _candidate, library_ids
from app.api.shapes import ApiError, hue_of, load_seasons, summary_json
from app.db import get_session
from app.models import Anime, AnimeSeason
from app.services import bangumi, schedule, tmdb
from app.services.finder import base_name
from app.services.names import normalize

router = APIRouter(prefix="/api/schedule")
SEASON_KEY = re.compile(r"(\d{4})-(01|04|07|10)")
SEASON_NO = re.compile(r"第\s*([一二三四五六七八九十\d]+)\s*[季期]|Season\s*(\d+)|(\d+)(?:st|nd|rd|th)\s+Season", re.I)


def season_number_of(name: str) -> int:
    from app.services.titles import _cn
    m = SEASON_NO.search(name or "")
    if not m:
        return 1
    return _cn(m.group(1)) if m.group(1) else int(m.group(2) or m.group(3))


class SyncIn(BaseModel):
    site: Literal["bgm_tv", "bangumi_data", "acgsecrets", "syoboi"] | None = None


async def sync(session: AsyncSession, key: str, site: str | None) -> dict:
    """Sync by hand: always downloads; the list stops at the first site that answers."""
    try:
        r = await schedule.sync_season(session, key, site, force=True)
    except bangumi.BangumiError as e:
        raise ApiError(e.code, 502)
    return {"site": r.site, "shows": r.shows, "tried": r.tried}


async def shows_for(session: AsyncSession, key: str) -> list[schedule.Show]:
    """The season's mixed list. bgm.tv's own list missing or old: the list is synced first, stopping at the first site
    that answers or whose saved list is fresh. 502 only when no site answers and none has the season saved."""
    if not await schedule.fresh(session, "bgm_tv", key):
        try:
            await schedule.sync_season(session, key)
        except bangumi.BangumiError:
            pass
    shows = await schedule.wall(session, key)
    if shows is None:
        raise ApiError("schedule_unreachable", 502)
    return shows


@router.get("/seasons")
async def list_schedule_seasons():
    return bangumi.season_index(date.today())


@router.get("/{key}")
async def get_schedule_wall(key: str, session: AsyncSession = Depends(get_session)):
    if not SEASON_KEY.fullmatch(key):
        raise ApiError("not_found", 404)
    entries = await shows_for(session, key)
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
                     "hue": hue_of(e.bangumi_id), "posterUrl": e.poster_url, "score": e.score, "status": status})
    season_meta = next((s for s in bangumi.season_index(today) if s["key"] == key), None)
    if season_meta is None:
        y, m = (int(p) for p in key.split("-"))
        season_meta = {"key": key, "year": y, "month": m, "quarter": bangumi.QUARTER.get(m, "winter")}
    return {"season": season_meta, "entries": rows,
            "counts": {"total": len(rows), "tracked": sum(1 for r in rows if r["status"]["tracked"])}}


@router.post("/{key}/sync")
async def sync_schedule(key: str, body: SyncIn, session: AsyncSession = Depends(get_session)):
    if not SEASON_KEY.fullmatch(key):
        raise ApiError("not_found", 404)
    return await sync(session, key, body.site)


@router.post("/entries/{bangumi_id}/match")
async def match_schedule_entry(bangumi_id: int, session: AsyncSession = Depends(get_session)):
    entry = await schedule.show(session, bangumi_id)
    if entry is None:
        raise ApiError("not_found", 404)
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
                      "premiere": entry.premiere, "hue": hue_of(entry.bangumi_id), "posterUrl": entry.poster_url, "tags": []},
            "candidates": candidates}
