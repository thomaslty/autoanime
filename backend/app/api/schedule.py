"""The 新番表 wall: the season's shows from bgm.tv, bangumi-data, acgsecrets and syoboi, each field from the highest site
that has it, with your status on each tile; Sync by hand; and the TMDB match for 追蹤."""
import asyncio
import re
from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.library import ScheduleSyncIn, _candidate, library_ids, sync_schedule_json
from app.api.shapes import ApiError, hue_of, load_seasons, summary_json
from app.db import get_session
from app.models import Anime, AnimeSeason, AnimeTvdbSeason
from app.services import bangumi, schedule, tmdb
from app.services.finder import base_name
from app.services.names import normalize
from app.services.schedule import season_number_of

router = APIRouter(prefix="/api/schedule")
SEASON_KEY = re.compile(r"(\d{4})-(01|04|07|10)")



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
    animes = {a.id: a for a in (await session.scalars(select(Anime))).all()}
    tracked = {(s.anime_id, s.season_number): s for s in (await session.scalars(select(AnimeSeason))).all()}
    links = {t.bangumi_subject_id: t for t in (await session.scalars(
        select(AnimeTvdbSeason).where(AnimeTvdbSeason.bangumi_subject_id.is_not(None)))).all()}
    names = {normalize(base_name(n)): a for a in animes.values() for n in (a.name_zh, a.name_original) if n}
    by_tmdb = {a.tmdb_id: a for a in animes.values()}
    tmdb_ids = await schedule.tmdb_ids(session, [e.bangumi_id for e in entries])
    spans, owned = await schedule.seasons_of_shows(session)
    out, matched, others = [], {}, {}
    for e in entries:
        link = links.get(e.bangumi_id)
        if link:
            # the tile was added as this season: tracked when the season is, else only added
            anime, number = animes[link.anime_id], link.season_number
        else:
            # your show by TMDB's id, else by its title
            anime = by_tmdb.get(tmdb_ids.get(e.bangumi_id)) or next(
                (names[n] for n in schedule.names_of(e.name_zh) + schedule.names_of(e.name_ja) if n in names), None)
            premiere = date.fromisoformat(e.premiere) if e.premiere else None
            number = schedule.season_for(e.name_zh, e.name_ja, premiere, spans.get(anime.id, {})) if anime else None
        season = tracked.get((anime.id, number)) if anime else None
        if season:
            matched[e.bangumi_id] = (anime, season)
        elif anime:
            others[e.bangumi_id] = {"tracked": False, **({"added": True} if link else {}), "animeId": anime.id, "seasonNumber": number,
                                    "seasonsInLibrary": [n for n in owned.get(anime.id, []) if n != number]}
        out.append(e)
    data = await load_seasons(session, [s.id for _, s in matched.values()])
    rows = []
    today = date.today()
    for e in out:
        status = others.get(e.bangumi_id, {"tracked": False})
        if e.bangumi_id in matched:
            anime, season = matched[e.bangumi_id]
            d = data[season.id]
            s = summary_json(d)
            aired = [x for x in d.episodes if x.anime_episode_state_code != "not_aired"]
            last = aired[-1] if aired else None
            new = bool(last and last.anime_episode_state_code == "in_library" and last.air_date and (today - last.air_date).days < 7)
            status = {"tracked": True, "animeId": anime.id, "seasonNumber": season.season_number, "owned": s["owned"], "aired": s["aired"], "total": s["total"],
                      "downloading": s["downloading"], "attention": s["attention"], "newThisWeek": new,
                      "seasonsInLibrary": [n for n in owned.get(anime.id, []) if n != season.season_number]}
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
async def sync_schedule(key: str, body: ScheduleSyncIn, session: AsyncSession = Depends(get_session)):
    if not SEASON_KEY.fullmatch(key):
        raise ApiError("not_found", 404)
    return await sync_schedule_json(session, key, body.site)


class MatchIn(BaseModel):
    q: str | None = None


@router.post("/entries/{bangumi_id}/match")
async def match_schedule_entry(bangumi_id: int, body: MatchIn | None = None, session: AsyncSession = Depends(get_session)):
    """The Add show dialog: TMDB shows found by the tile's Chinese name and by its Japanese name, ranked against the tile;
    with q, your own TMDB search, judged against the tile the same way, in TMDB's order."""
    entry = await schedule.show(session, bangumi_id)
    if entry is None:
        raise ApiError("not_found", 404)
    wanted = max(season_number_of(entry.name_zh), season_number_of(entry.name_ja))
    q = (body.q or "").strip() if body else ""
    try:
        if q:
            shows = (await tmdb.search(q))[:8]
        else:
            shows = []
            for name in (base_name(entry.name_zh), base_name(entry.name_ja)):
                found = [r for r in await tmdb.search(name) if r.animation][:3] if name else []
                shows += [r for r in found if r.tmdb_id not in {s.tmdb_id for s in shows}]
        ids = await library_ids(session)
        candidates = list(await asyncio.gather(*(_candidate(s, ids) for s in shows)))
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
        suggested = next((s for s in c["seasons"] if s["number"] == c["suggestedSeason"]), None)
        days = abs((date.fromisoformat(suggested["airDate"]) - premiere).days) if premiere and suggested and suggested["airDate"] else None
        same_name = normalize(base_name(c["nameZh"])) == normalize(base_name(entry.name_zh)) or normalize(c["nameOriginal"]) == normalize(base_name(entry.name_ja))
        close = days is not None and days <= 21
        c["why"] = {"sameName": same_name, "premiereDays": days}
        c["confidence"] = "high" if close and same_name else "medium" if close or same_name else "low"
    if not q:
        candidates.sort(key=lambda c: {"high": 0, "medium": 1, "low": 2}[c["confidence"]])
    return {"entry": {"bangumiId": entry.bangumi_id, "nameZh": entry.name_zh, "nameJa": entry.name_ja, "weekday": entry.weekday,
                      "premiere": entry.premiere, "hue": hue_of(entry.bangumi_id), "posterUrl": entry.poster_url, "tags": []},
            "candidates": candidates}
