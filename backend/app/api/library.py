"""My Anime, the detail page, seasons, links and episodes; tracking; TMDB search; the release finder."""
import asyncio
import logging
import re
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import queue
from app.api.shapes import (
    ApiError,
    anime_fields,
    card_json,
    hue_of,
    library_offline,
    load_groups,
    load_seasons,
    publish_episode,
    release_json,
    season_json,
)
from app.db import get_session
from app.events import hub
from app.models import (
    Anime,
    AnimeEpisode,
    AnimeEpisodeEvent,
    AnimeSeason,
    AnimeSeasonLink,
    AnimeSeasonRelease,
    AnimeTvdbSeason,
    CollectionFile,
    Subgroup,
    SubtitleChoice,
    Torrent,
)
from app.services import (
    bangumi, catalog, collections, dmhy, finder, folders, images, library, matcher, schedule, settings_row, storage, subgroups, titles,
    tmdb, tvdb,
)

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)
ROWS = ("airing", "files", "mode", "year")
SHOWN_YEARS = 6


# --- library ------------------------------------------------------------------------

async def _cards(session: AsyncSession) -> list[dict]:
    animes = (await session.scalars(select(Anime))).all()
    seasons = (await session.scalars(select(AnimeSeason).order_by(AnimeSeason.season_number))).all()
    data = await load_seasons(session, [s.id for s in seasons])
    by_anime: dict[int, list] = {}
    for s in seasons:
        by_anime.setdefault(s.anime_id, []).append(data[s.id])
    tvdb_seasons: dict[int, list[AnimeTvdbSeason]] = {}
    for t in (await session.scalars(select(AnimeTvdbSeason).order_by(AnimeTvdbSeason.season_number))).all():
        tvdb_seasons.setdefault(t.anime_id, []).append(t)
    return [card_json(a, by_anime.get(a.id, []), tvdb_seasons.get(a.id, [])) for a in sorted(animes, key=lambda a: -a.id)]


@router.get("/anime")
async def list_anime(airing: str = "all", files: str = "all", mode: str = "all", year: str = "all", q: str = "",
                     session: AsyncSession = Depends(get_session)):
    cards = await _cards(session)
    total = len(cards)
    years = sorted({c["year"] for c in cards}, reverse=True)
    cutoff = years[min(len(years), SHOWN_YEARS) - 1] if years else 0
    picked = {"airing": airing, "files": files, "mode": mode, "year": year}

    def value(card, row):
        if row == "files":
            return card["files"]["state"]
        if row == "year":
            return str(card["year"]) if card["year"] >= cutoff else "older"
        return card[row]

    if q.strip():
        s = q.strip().lower()
        cards = [c for c in cards if any(s in (n or "").lower() for n in (c["nameZh"], c["nameOriginal"], c["nameEn"]))]

    def matches(card, except_row=None):
        return all(r == except_row or picked[r] == "all" or value(card, r) == picked[r] for r in ROWS)

    facets = {}
    for row in ROWS:
        counts = {"all": 0}
        for c in cards:
            if matches(c, row):
                counts["all"] += 1
                v = value(c, row)
                if v:
                    counts[v] = counts.get(v, 0) + 1
        facets[row] = counts
    return {"items": [c for c in cards if matches(c)], "total": total,
            "years": [str(y) for y in years[:SHOWN_YEARS]] + (["older"] if len(years) > SHOWN_YEARS else []), "facets": facets}


async def _anime(session: AsyncSession, anime_id: int) -> Anime:
    a = await session.get(Anime, anime_id)
    if a is None:
        raise ApiError("not_found", 404)
    return a


@router.get("/anime/{anime_id}")
async def get_anime(anime_id: int, session: AsyncSession = Depends(get_session)):
    a = await _anime(session, anime_id)
    seasons = (await session.scalars(select(AnimeSeason).where(AnimeSeason.anime_id == a.id).order_by(AnimeSeason.season_number))).all()
    data = await load_seasons(session, [s.id for s in seasons])
    offline = await library_offline(session)
    from app.api.shapes import airing_of
    out = []
    for s in seasons:
        j = season_json(data[s.id], offline)
        j["schedule"] = await schedule.show_line(session, a, s, date.fromisoformat(j["premiere"]) if j["premiere"] else None)
        out.append({**j, "tracked": True})
    # every other season TheTVDB lists, untracked
    tracked = {s.season_number for s in seasons}
    tvdb_seasons = (await session.scalars(select(AnimeTvdbSeason).where(AnimeTvdbSeason.anime_id == a.id)
                                          .order_by(AnimeTvdbSeason.season_number))).all()
    for t in tvdb_seasons:
        if t.season_number not in tracked:
            out.append({"id": None, "animeId": a.id, "number": t.season_number, "tracked": False, "episodeCount": t.episode_count,
                        "premiere": t.first_air_date.isoformat() if t.first_air_date else None})
    out.sort(key=lambda s: s["number"])
    return {**anime_fields(a), "tvdbName": library.series_title(a.library_folder), "airing": airing_of(a, list(data.values()), tvdb_seasons[-1] if tvdb_seasons else None),
            "seasons": out, "libraryOffline": offline}


class ScheduleSyncIn(BaseModel):
    site: Literal["bgm_tv", "bangumi_data", "acgsecrets", "syoboi"] | None = None


async def sync_schedule_json(session: AsyncSession, key: str, site: str | None) -> dict:
    """Sync by hand (Schedule page and anime page): always downloads; the list stops at the first site that answers."""
    try:
        r = await schedule.sync_season(session, key, site, force=True)
    except bangumi.BangumiError as e:
        raise ApiError(e.code, 502)
    return {"site": r.site, "shows": r.shows, "tried": r.tried}


@router.post("/seasons/{season_id}/schedule-sync")
async def sync_season_schedule(season_id: int, body: ScheduleSyncIn, session: AsyncSession = Depends(get_session)):
    """Sync the Schedule season this season's first episode aired in, then answer its new schedule line."""
    season = await session.get(AnimeSeason, season_id)
    premiere = await session.scalar(select(func.min(AnimeEpisode.air_date)).where(AnimeEpisode.anime_season_id == season_id))
    if season is None or premiere is None:
        raise ApiError("not_found", 404)
    out = await sync_schedule_json(session, bangumi.season_key(premiere), body.site)
    season = await session.get(AnimeSeason, season_id)
    out["schedule"] = await schedule.show_line(session, await session.get(Anime, season.anime_id), season, premiere)
    return out


class AnimePatch(BaseModel):
    nameZh: str | None = None


@router.patch("/anime/{anime_id}")
async def update_anime(anime_id: int, body: AnimePatch, session: AsyncSession = Depends(get_session)):
    a = await _anime(session, anime_id)
    if body.nameZh and body.nameZh.strip():
        a.name_zh, a.name_zh_set_by_user = body.nameZh.strip(), True
    await session.commit()
    log.info("show %s: name set to %s", a.id, a.name_zh)
    return next(c for c in await _cards(session) if c["id"] == a.id)


# --- TMDB search and track ----------------------------------------------------------

async def _candidate(show: tmdb.TmdbShow, library_ids: dict[int, int], full: tmdb.TmdbShow | None = None) -> dict:
    full = full or await tmdb.details(show.tmdb_id)
    seasons, status = [], "continuing"
    name_en, other_names = full.name_en, full.alt_titles
    if full.tvdb_id:
        try:
            series = await tvdb.series(full.tvdb_id)
            seasons = [{"number": n, "episodeCount": len(series.season(n)),
                        "airDate": next((e.air_date.isoformat() for e in series.season(n) if e.air_date), None)}
                       for n in series.season_numbers]
            name_en, other_names = series.name_en or full.name_en, series.aliases + full.alt_titles
            status = series.status
        except tvdb.TvdbError as e:
            log.warning("show tmdb-%s: TheTVDB did not answer, its seasons and English name come from TMDB only: %s", full.tmdb_id, e.code)
    # The same name track_anime gives the folder, so the dialog shows the folder that will be made.
    title = await asyncio.to_thread(library.folder_title, name_en, other_names, full.name_original or full.name_zh)
    return {"tmdbId": full.tmdb_id, "tvdbId": full.tvdb_id, "tvdbName": library.sonarr_clean(title),
            "nameZh": full.name_zh, "nameOriginal": full.name_original, "nameEn": full.name_en, "firstAirYear": full.first_air_year,
            "overview": full.overview, "posterUrl": images.poster_src(full.poster_url), "hue": hue_of(full.tmdb_id), "seasons": seasons,
            "status": status, "inLibrary": library_ids.get(full.tmdb_id)}


async def library_ids(session: AsyncSession) -> dict[int, int]:
    return {t: i for t, i in (await session.execute(select(Anime.tmdb_id, Anime.id))).all()}


@router.get("/tmdb/search")
async def search_tmdb(q: str, session: AsyncSession = Depends(get_session)):
    if not q.strip():
        return []
    try:
        shows = (await tmdb.search(q.strip()))[:8]
        ids = await library_ids(session)
        return list(await asyncio.gather(*(_candidate(s, ids) for s in shows)))
    except tmdb.TmdbError:
        raise ApiError("tmdb_unreachable", 502)


class LinkIn(BaseModel):
    url: str
    keyword: str = ""
    group: str | None = None
    teamId: int | None = None
    filter: str


class TrackIn(BaseModel):
    tmdbId: int
    tvdbId: int | None = None
    nameZh: str | None = None
    seasonNumber: int = 1
    mode: str = "auto"
    offset: int = 0
    backfill: bool = True
    link: LinkIn | None = None
    subtitle: str = "track:zh-Hant"   # a subtitle_choice code: keep, track:zh-Hant or track:zh-Hans


async def _subtitle_choice(session: AsyncSession, code: str) -> str:
    """A subtitle_choice code, or 422 like any other field that does not read."""
    if await session.get(SubtitleChoice, code) is None:
        raise ApiError("invalid_request", 422, errors=[f"unknown subtitle choice: {code}"])
    return code


async def _subgroup_for(session: AsyncSession, name: str | None, team_id: int | None) -> Subgroup | None:
    groups = await subgroups.ordered(session)
    if team_id:
        g = next((g for g in groups if g.dmhy_team_id == team_id), None)
        if g:
            return g
    if name:
        from app.services.names import normalize
        return next((g for g in groups if g.name and normalize(g.name) == normalize(name)), None)
    return None


async def _add_link(session: AsyncSession, season: AnimeSeason, link: LinkIn) -> AnimeSeasonLink:
    try:
        titles.filter_to_regex(link.filter)
    except titles.FilterError:
        raise ApiError("filter_missing_ep")
    position = (await session.scalar(select(func.max(AnimeSeasonLink.position)).where(AnimeSeasonLink.anime_season_id == season.id))) or 0
    g = await _subgroup_for(session, link.group, link.teamId)
    row = AnimeSeasonLink(anime_season_id=season.id, position=position + 1, url=link.url, keyword=link.keyword,
                          subgroup_id=g.id if g else None, episode_filter=link.filter)
    session.add(row)
    await session.flush()
    return row


async def _fetch_now(session: AsyncSession, link: AnimeSeasonLink) -> None:
    """Fetch one link inside the request, so the screen shows matches at once. A failure is left to the queue."""
    try:
        items = await dmhy.fetch(link.url)
    except dmhy.FeedError as e:
        link.error_reason_code, link.error_http_status_number = e.code, e.http_status
        log.warning("link %s: RSS fetch failed: %s %s, the queue tries again", link.id, e.code, e.http_status or "")
        return
    await matcher.store_items(session, link, items)
    link.error_reason_code = link.error_http_status_number = None
    link.last_fetched_time = queue.now()


async def _show(session: AsyncSession, tmdb_id: int, tvdb_id: int | None = None, name_zh: str | None = None, folder: str = ""):
    """The show from TMDB and TheTVDB, saved when it is new. `folder`: the name of the folder in /media you matched to it, whose
    TheTVDB id counts when TMDB has none. Returns the anime, TMDB's show and TheTVDB's series."""
    try:
        show = folders.with_id(await tmdb.details(tmdb_id), folder)
        tvdb_id = tvdb_id or show.tvdb_id
        series = await tvdb.series(tvdb_id) if tvdb_id else None
    except tmdb.TmdbError:
        raise ApiError("tmdb_unreachable", 502)
    except tvdb.TvdbError:
        raise ApiError("tvdb_unreachable", 502)
    anime = await catalog.ensure_anime(
        session, tmdb_id=show.tmdb_id, tvdb_id=tvdb_id, name_zh=name_zh or show.name_zh, name_original=show.name_original,
        name_en=(series.name_en if series else None) or show.name_en, year=(series.year if series else None) or show.first_air_year,
        overview=show.overview, poster_url=show.poster_url, status=series.status if series else "continuing",
        other_names=(series.aliases if series else []) + show.alt_titles)
    if name_zh and name_zh.strip() != show.name_zh and anime.name_zh == name_zh:
        anime.name_zh_set_by_user = True
    return anime, show, series


class AddIn(BaseModel):
    tmdbId: int
    bangumiId: int | None = None
    seasonNumber: int | None = None


@router.post("/anime/add")
async def add_anime(body: AddIn, session: AsyncSession = Depends(get_session)):
    """Add a show the way Sonarr adds a series: the show and the seasons TheTVDB lists are saved, none is tracked, nothing
    downloads. Answers the season to open: the one asked, else the top tracked one, else TheTVDB's last. From a Schedule
    tile, that season remembers the tile."""
    anime, show, series = await _show(session, body.tmdbId)
    await catalog.refresh_anime(session, anime, show, series)
    rows = (await session.scalars(select(AnimeTvdbSeason).where(AnimeTvdbSeason.anime_id == anime.id)
                                  .order_by(AnimeTvdbSeason.season_number))).all()
    tracked = (await session.scalars(select(AnimeSeason.season_number).where(AnimeSeason.anime_id == anime.id, AnimeSeason.season_number > 0))).all()
    number = body.seasonNumber or (max(tracked) if tracked else rows[-1].season_number if rows else 1)
    row = next((r for r in rows if r.season_number == number), None)
    if not rows:
        # no season list from TheTVDB yet (no TheTVDB id, or no episodes there): one season stands in, so it can be tracked
        row = AnimeTvdbSeason(anime_id=anime.id, season_number=number, episode_count=0)
        session.add(row)
    if body.bangumiId and row and await schedule.show(session, body.bangumiId) is not None:  # never a link to a show no site saved
        await session.execute(update(AnimeTvdbSeason).where(AnimeTvdbSeason.bangumi_subject_id == body.bangumiId).values(bangumi_subject_id=None))
        row.bangumi_subject_id = body.bangumiId
    await session.commit()
    return {"animeId": anime.id, "seasonNumber": number}


@router.post("/anime")
async def track_anime(body: TrackIn, session: AsyncSession = Depends(get_session)):
    subtitle = await _subtitle_choice(session, body.subtitle)
    anime, show, series = await _show(session, body.tmdbId, body.tvdbId, body.nameZh)
    episodes = series.season(body.seasonNumber) if series else []
    season = await catalog.ensure_season(session, anime, body.seasonNumber, episodes, mode=body.mode, offset=body.offset)
    season.subtitle_choice_code = subtitle
    await catalog.refresh_anime(session, anime, show, series)
    link = await _add_link(session, season, body.link) if body.link else None
    if link:
        await _fetch_now(session, link)
    queued = await matcher.choose_releases(session, season)
    if body.mode == "auto" and not body.backfill:
        # Aired episodes wait for you; only new ones download by themselves.
        for ep in (await session.scalars(select(AnimeEpisode).where(AnimeEpisode.id.in_(queued)))).all():
            ep.anime_episode_state_code = "available"
        queued = []
    await session.commit()
    for episode_id in queued:
        await queue.defer("download_episode", lock=f"download-{episode_id}", episode_id=episode_id)
    if link:
        hub.publish("season.updated", {"seasonId": season.id})
    log.info("tracked show %s %s season %d, %s, %d episodes queued", anime.id, anime.name_zh, body.seasonNumber, body.mode, len(queued))
    return {"animeId": anime.id, "seasonId": season.id, "queued": len(queued)}


# --- the release finder -------------------------------------------------------------

class FindIn(BaseModel):
    tmdbId: int | None = None
    tvdbId: int | None = None
    nameZh: str
    nameOriginal: str = ""
    seasonNumber: int = 1
    episodeCount: int = 12
    premiere: date | None = None
    previousSeasonEpisodes: int = 0
    keywords: list[str] | None = None


@router.post("/seasons/find-releases")
async def find_releases(body: FindIn, session: AsyncSession = Depends(get_session)):
    try:
        anime = await session.scalar(select(Anime).where(Anime.tmdb_id == body.tmdbId)) if body.tmdbId else None
        season = await session.scalar(select(AnimeSeason).where(
            AnimeSeason.anime_id == anime.id, AnimeSeason.season_number == body.seasonNumber)) if anime and anime.last_fetched_time else None
        if season:
            q = await finder.season_query_from_db(session, anime, season, name_zh=body.nameZh, keywords_=body.keywords)
        elif body.tmdbId:
            q = await finder.season_query(body.tmdbId, body.seasonNumber, name_zh=body.nameZh, tvdb_id=body.tvdbId, keywords_=body.keywords)
        else:
            q = finder.SeasonQuery(name_zh=body.nameZh, name_original=body.nameOriginal, season_number=body.seasonNumber,
                                   episode_count=body.episodeCount, premiere=body.premiere,
                                   previous_season_episodes=body.previousSeasonEpisodes, keywords=body.keywords)
        s = await settings_row.load(session)
        return await finder.find_releases(q, await subgroups.ordered(session), s.llm_enabled)
    except dmhy.FeedError:
        raise ApiError("dmhy_unreachable", 502)
    except (tmdb.TmdbError, tvdb.TvdbError):
        raise ApiError("tmdb_unreachable", 502)


@router.post("/seasons/{season_id}/find-collections")
async def find_collections(season_id: int, session: AsyncSession = Depends(get_session)):
    """Backfill's search for one season; its steps go out as `backfill.step` events while it runs."""
    season = await _season(session, season_id)
    anime = await session.get(Anime, season.anime_id)
    try:
        return await finder.find_collections(session, anime, season,
                                             lambda steps: hub.publish("backfill.step", {"seasonId": season_id, "steps": steps}))
    except dmhy.FeedError:
        raise ApiError("dmhy_unreachable", 502)


class PreviewIn(BaseModel):
    filter: str
    offset: int = 0
    sample: list[dict]


@router.post("/seasons/preview-link")
async def preview_link(body: PreviewIn):
    try:
        return finder.preview(body.filter, body.offset, body.sample)
    except titles.FilterError:
        raise ApiError("filter_missing_ep")


# --- seasons and links --------------------------------------------------------------

async def _season_out(session: AsyncSession, season_id: int) -> dict:
    data = await load_seasons(session, [season_id])
    if season_id not in data:
        raise ApiError("not_found", 404)
    return season_json(data[season_id], await library_offline(session))


async def _season(session: AsyncSession, season_id: int) -> AnimeSeason:
    s = await session.get(AnimeSeason, season_id)
    if s is None:
        raise ApiError("not_found", 404)
    return s


class SeasonPatch(BaseModel):
    mode: str | None = None
    offset: int | None = None
    subtitle: str | None = None


@router.patch("/seasons/{season_id}")
async def update_season(season_id: int, body: SeasonPatch, session: AsyncSession = Depends(get_session)):
    season = await _season(session, season_id)
    queued = []
    if body.mode == "auto" and season.download_mode_code != "auto":
        try:  # auto queues every Available episode at once, so the ones you already have are found first
            await catalog.look_for_files(session, await session.get(Anime, season.anime_id))
        except storage.StorageUnreachable:
            raise ApiError("library_unreachable", 503)
    if body.subtitle is not None:
        season.subtitle_choice_code = await _subtitle_choice(session, body.subtitle)
    if body.offset is not None and body.offset != season.episode_offset:
        season.episode_offset = body.offset
        await matcher.rematch_season(session, season)
    if body.mode in ("auto", "manual") and body.mode != season.download_mode_code:
        queued = await matcher.set_mode(session, season, body.mode)
    queued += await matcher.choose_releases(session, season)
    await session.commit()
    log.info("season %s: offset %s, %s, %d episodes queued", season_id, season.episode_offset, season.download_mode_code, len(queued))
    for episode_id in queued:
        await queue.defer("download_episode", lock=f"download-{episode_id}", episode_id=episode_id)
    return await _season_out(session, season_id)


@router.post("/seasons/{season_id}/links")
async def add_season_link(season_id: int, body: LinkIn, session: AsyncSession = Depends(get_session)):
    season = await _season(session, season_id)
    link = await _add_link(session, season, body)
    await _fetch_now(session, link)
    queued = await matcher.choose_releases(session, season)
    await session.commit()
    log.info("season %s: link %s added, filter %s: %s", season_id, link.id, link.episode_filter, link.url)
    for episode_id in queued:
        await queue.defer("download_episode", lock=f"download-{episode_id}", episode_id=episode_id)
    return await _season_out(session, season_id)


class LinkPatch(BaseModel):
    url: str | None = None
    keyword: str | None = None
    filter: str | None = None


@router.patch("/links/{link_id}")
async def update_season_link(link_id: int, body: LinkPatch, session: AsyncSession = Depends(get_session)):
    link = await session.get(AnimeSeasonLink, link_id)
    if link is None:
        raise ApiError("not_found", 404)
    if body.filter is not None:
        try:
            titles.filter_to_regex(body.filter)
        except titles.FilterError:
            raise ApiError("filter_missing_ep")
        link.episode_filter = body.filter
    if body.url:
        link.url = body.url
        if body.keyword is None:  # the card shows the keyword of the link you pasted
            from urllib.parse import parse_qs, urlparse
            link.keyword = parse_qs(urlparse(body.url).query).get("keyword", [""])[0]
    if body.keyword is not None:
        link.keyword = body.keyword
    season = await _season(session, link.anime_season_id)
    await matcher.rematch_season(session, season)
    queued = await matcher.choose_releases(session, season)
    await session.commit()
    log.info("link %s changed: %s", link.id, body.model_dump(exclude_none=True))
    for episode_id in queued:
        await queue.defer("download_episode", lock=f"download-{episode_id}", episode_id=episode_id)
    return await _season_out(session, season.id)


@router.delete("/links/{link_id}")
async def remove_season_link(link_id: int, session: AsyncSession = Depends(get_session)):
    """Releases already chosen stay chosen; nothing downloads again."""
    link = await session.get(AnimeSeasonLink, link_id)
    if link is None:
        raise ApiError("not_found", 404)
    season_id = link.anime_season_id
    await session.delete(link)
    await session.flush()
    for i, l in enumerate((await session.scalars(select(AnimeSeasonLink).where(AnimeSeasonLink.anime_season_id == season_id).order_by(AnimeSeasonLink.position))).all(), 1):
        l.position = i
    await session.commit()
    log.info("season %s: link %s removed", season_id, link_id)
    return await _season_out(session, season_id)


class LinkSubgroupIn(BaseModel):
    subgroupId: int | None = None
    name: str | None = None
    pattern: str | None = None
    teamId: int | None = None
    languages: list[str] | None = None


async def _link(session: AsyncSession, link_id: int) -> AnimeSeasonLink:
    link = await session.get(AnimeSeasonLink, link_id)
    if link is None:
        raise ApiError("not_found", 404)
    return link


@router.get("/links/{link_id}/subgroup")
async def recognize_link_subgroup(link_id: int, session: AsyncSession = Depends(get_session)):
    """The group of a link: read by code, by the AI when code finds no name, or left for you."""
    return await subgroups.recognize(session, await _link(session, link_id))


@router.post("/links/{link_id}/subgroup")
async def set_link_subgroup(link_id: int, body: LinkSubgroupIn, session: AsyncSession = Depends(get_session)):
    """Tie the link to a group on your list, or add the group at the bottom of the list first."""
    link = await _link(session, link_id)
    if body.subgroupId:
        group = await session.get(Subgroup, body.subgroupId)
        if group is None:
            raise ApiError("not_found", 404)
    else:
        group = await _subgroup_for(session, body.name, body.teamId)
        if group is None:
            try:
                re.compile(body.pattern or "")
            except re.error:
                raise ApiError("invalid_pattern")
            if not (body.name or body.teamId):
                raise ApiError("invalid_pattern")
            read, _ = await subgroups.link_titles(session, link)
            pattern = body.pattern or (subgroups.rule_for(body.name, read) if body.name else None)
            group = await subgroups.add(session, name=body.name, pattern=pattern, team_id=body.teamId,
                                        language=(body.languages or [None])[0])
            group.sample_title = next((t for t in read if subgroups.find([group], t)), None)
    await subgroups.attach(session, link, group)
    await session.commit()
    log.info("link %s: group %s (%s)", link.id, group.name, group.subgroup_source_code)
    return await _season_out(session, link.anime_season_id)


class ReorderIn(BaseModel):
    linkIds: list[int]


@router.post("/seasons/{season_id}/links/reorder")
async def reorder_season_links(season_id: int, body: ReorderIn, session: AsyncSession = Depends(get_session)):
    await _season(session, season_id)
    links = {l.id: l for l in (await session.scalars(select(AnimeSeasonLink).where(AnimeSeasonLink.anime_season_id == season_id))).all()}
    for i, lid in enumerate([x for x in body.linkIds if x in links], 1):
        links[lid].position = i
    await session.commit()
    log.info("season %s: links in order %s", season_id, body.linkIds)
    return await _season_out(session, season_id)


@router.post("/seasons/{season_id}/check")
async def check_season_now(season_id: int, session: AsyncSession = Depends(get_session)):
    season = await _season(session, season_id)
    links = (await session.scalars(select(AnimeSeasonLink).where(AnimeSeasonLink.anime_season_id == season_id).order_by(AnimeSeasonLink.position))).all()
    failed = None
    for link in links:
        await _fetch_now(session, link)
        if link.error_reason_code and failed is None:
            failed = link
    season.last_checked_time = queue.now()
    queued = await matcher.choose_releases(session, season)
    await session.commit()
    for episode_id in queued:
        await queue.defer("download_episode", lock=f"download-{episode_id}", episode_id=episode_id)
    if failed:
        await queue.defer("fetch_feed", lock=f"fetch-{failed.id}", link_id=failed.id)
        raise ApiError(failed.error_reason_code, 502, status=failed.error_http_status_number)
    return await _season_out(session, season_id)


# --- episodes -----------------------------------------------------------------------

async def _episode(session: AsyncSession, episode_id: int) -> AnimeEpisode:
    ep = await session.get(AnimeEpisode, episode_id)
    if ep is None:
        raise ApiError("not_found", 404)
    return ep


async def _episode_out(session: AsyncSession, ep: AnimeEpisode) -> dict:
    return await publish_episode(session, ep.id)


@router.post("/episodes/{episode_id}/download")
async def download_episode(episode_id: int, session: AsyncSession = Depends(get_session)):
    from app.services import downloads
    ep = await _episode(session, episode_id)
    if ep.anime_season_release_id is None:
        raise ApiError("no_release", 409)
    await downloads.start_download(session, ep)
    log.info("ep %s: download started", ep.id)
    return await _episode_out(session, ep)


@router.get("/episodes/{episode_id}/releases")
async def list_episode_releases(episode_id: int, session: AsyncSession = Depends(get_session)):
    ep = await _episode(session, episode_id)
    groups = await load_groups(session)
    rels = (await session.scalars(select(AnimeSeasonRelease).where(
        AnimeSeasonRelease.anime_season_id == ep.anime_season_id,
        (AnimeSeasonRelease.anime_episode_id == ep.id) | (AnimeSeasonRelease.id == ep.anime_season_release_id)))).all()
    return {"current": ep.anime_season_release_id, "releases": [release_json(r, ep.episode_number, groups) for r in rels]}


async def _replace_release(session: AsyncSession, ep: AnimeEpisode, release: AnimeSeasonRelease) -> dict:
    """The old torrent and file go, so the episode never has two; then the new release downloads. Refused while /media
    is lost: the old file could not go, and the new one would land beside it under another name."""
    from app.services import downloads
    if ep.file_path and await library_offline(session):
        raise ApiError("library_unreachable", 409)
    if ep.anime_season_release_id and ep.anime_season_release_id != release.id:
        old = await session.scalar(select(Torrent).where(Torrent.anime_season_release_id == ep.anime_season_release_id))
        if old is not None:
            await downloads.stop_torrent(session, old, delete_files=True)
    session.add(AnimeEpisodeEvent(anime_episode_id=ep.id, anime_episode_event_type_code="release_replaced", description=release.title))
    if ep.file_path and library.root_reachable(expect_files=True):
        try:
            library.delete_file(ep.file_path)
        except library.LibraryUnreachable:
            pass
    # an episode a collection brought leaves it: the check then reads the new download, not the pack's file
    left = set((await session.scalars(select(CollectionFile.collection_id).where(CollectionFile.anime_episode_id == ep.id))).all())
    await session.execute(update(CollectionFile).where(CollectionFile.anime_episode_id == ep.id,
                                                       CollectionFile.collection_file_state_code != "in_library")
                          .values(collection_file_state_code="skipped"))
    await session.execute(update(CollectionFile).where(CollectionFile.anime_episode_id == ep.id).values(anime_episode_id=None))
    ep.anime_season_release_id, ep.file_path, ep.file_size_bytes = release.id, None, None
    ep.anime_episode_state_code = "available"
    await session.flush()
    await downloads.start_download(session, ep)
    for collection_id in left:   # it may have been the collection's last episode still on its way
        if await collections.finish_if_done(session, collection_id):
            await queue.publish_collection(collection_id)
    return await _episode_out(session, ep)


@router.put("/episodes/{episode_id}/release")
async def set_episode_release(episode_id: int, request: Request, session: AsyncSession = Depends(get_session)):
    ep = await _episode(session, episode_id)
    season = await _season(session, ep.anime_season_id)
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("multipart/"):
        form = await request.form()
        upload = form.get("torrent")
        if not isinstance(upload, UploadFile) and not hasattr(upload, "read"):
            raise ApiError("invalid_torrent")
        data = await upload.read()
        try:
            import libtorrent as lt
            ti = lt.torrent_info(lt.bdecode(data))
        except Exception:
            raise ApiError("invalid_torrent")
        info_hash, title, source, magnet, size = str(ti.info_hashes().v1), ti.name(), "torrent", None, ti.total_size()
    else:
        body = await request.json()
        if body.get("releaseId"):
            release = await session.get(AnimeSeasonRelease, int(body["releaseId"]))
            if release is None or release.anime_season_id != season.id:
                raise ApiError("not_found", 404)
            if release.id == ep.anime_season_release_id:
                return await _episode_out(session, ep)
            taken = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.anime_season_release_id == release.id))
            if taken is not None:
                raise ApiError("release_in_use", 409, episode=taken.episode_number)
            release.anime_episode_id = ep.id
            out = await _replace_release(session, ep, release)
            await session.commit()
            return out
        magnet = (body.get("magnet") or "").strip()
        info_hash = dmhy.info_hash_of(magnet) if magnet.startswith("magnet:?") else None
        try:
            import libtorrent as lt
            lt.parse_magnet_uri(magnet)  # libtorrent must accept it before the old release and file go
        except Exception:
            info_hash = None
        if not info_hash:
            raise ApiError("invalid_magnet")
        import urllib.parse
        dn = urllib.parse.parse_qs(urllib.parse.urlparse(magnet).query).get("dn", [""])[0]
        title, source, data, size = dn or f"magnet {info_hash[:8]}…", "magnet", None, None
    release = await session.scalar(select(AnimeSeasonRelease).where(
        AnimeSeasonRelease.anime_season_id == season.id, AnimeSeasonRelease.info_hash == info_hash))
    if release is None:
        groups = await subgroups.ordered(session)
        g = subgroups.find(groups, title)
        release = AnimeSeasonRelease(anime_season_id=season.id, anime_episode_id=ep.id, release_source_code=source,
                                     subgroup_id=g.id if g else None, title=title, info_hash=info_hash, magnet_uri=magnet,
                                     torrent_file=data, size_bytes=size, published_time=queue.now(),
                                     rss_episode_number=ep.episode_number + season.episode_offset)
        session.add(release)
        await session.flush()
    elif release.id == ep.anime_season_release_id:
        return await _episode_out(session, ep)
    else:
        taken = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.anime_season_release_id == release.id))
        if taken is not None:
            raise ApiError("release_in_use", 409, episode=taken.episode_number)
    out = await _replace_release(session, ep, release)
    await session.commit()
    log.info("ep %s: release replaced by %s %s", ep.id, release.id, release.title)
    return out


class EpisodePatch(BaseModel):
    subtitle: str | None = None   # a subtitle_choice code; null: follow the season; left out: unchanged


@router.patch("/episodes/{episode_id}")
async def update_episode(episode_id: int, body: EpisodePatch, session: AsyncSession = Depends(get_session)):
    """One episode's own subtitle pick. The check reads it, so an episode already checked keeps its plan until it downloads again."""
    ep = await _episode(session, episode_id)
    if "subtitle" in body.model_fields_set:
        ep.subtitle_choice_code = await _subtitle_choice(session, body.subtitle) if body.subtitle else None
    await session.commit()
    return await _episode_out(session, ep)


class SkipIn(BaseModel):
    skip: bool = True


@router.post("/episodes/{episode_id}/skip")
async def skip_episode(episode_id: int, body: SkipIn, session: AsyncSession = Depends(get_session)):
    ep = await _episode(session, episode_id)
    season = await _season(session, ep.anime_season_id)
    if body.skip:
        ep.anime_episode_state_code = "skipped"
    else:
        aired = ep.air_date is not None and ep.air_date <= date.today()
        ep.anime_episode_state_code = ("queued" if season.download_mode_code == "auto" else "available") if ep.anime_season_release_id \
            else ("wanted" if aired else "not_aired")
    await session.commit()
    log.info("ep %s: %s", ep.id, "skipped" if body.skip else f"no longer skipped, now {ep.anime_episode_state_code}")
    if ep.anime_episode_state_code == "queued":
        await queue.defer("download_episode", lock=f"download-{ep.id}", episode_id=ep.id)
    return await _episode_out(session, ep)


@router.delete("/episodes/{episode_id}/file")
async def delete_episode_file(episode_id: int, session: AsyncSession = Depends(get_session)):
    """Frees space; at the next feed check an auto season downloads the episode again and a manual one offers it."""
    ep = await _episode(session, episode_id)
    try:
        library.delete_file(ep.file_path)
    except library.LibraryUnreachable:
        raise ApiError("library_unreachable", 409)
    log.info("ep %s: file deleted: %s", ep.id, ep.file_path)
    session.add(AnimeEpisodeEvent(anime_episode_id=ep.id, anime_episode_event_type_code="file_deleted", description=ep.file_path or ""))
    ep.file_path, ep.file_size_bytes, ep.anime_episode_state_code = None, None, "removed"
    await session.commit()
    return await _episode_out(session, ep)


@router.post("/episodes/{episode_id}/media/keep")
async def keep_episode_file(episode_id: int, session: AsyncSession = Depends(get_session)):
    """No Chinese subtitles, or a failed check: into the library as it is."""
    from app.services import pipeline
    ep = await _episode(session, episode_id)
    if not await pipeline.keep(session, ep):
        raise ApiError("invalid_request")
    t = await pipeline.torrent_of(session, ep)
    await queue.queue_media("import_episode", ep.id, t.id if t else None)
    log.info("ep %s: kept as it is, importing", ep.id)
    return await _episode_out(session, ep)


@router.post("/episodes/{episode_id}/media/retry")
async def retry_episode_media(episode_id: int, session: AsyncSession = Depends(get_session)):
    """Check again, or convert again from the start."""
    from app.services import collections, pipeline
    ep = await _episode(session, episode_id)
    job = await pipeline.retry(session, ep)
    if job is None:
        raise ApiError("invalid_request")
    in_collection = await collections.file_of_episode(session, ep.id) is not None
    await queue.queue_media(job, ep.id, priority=pipeline.COLLECTION_PRIORITY if in_collection else pipeline.WEEKLY_PRIORITY)
    log.info("ep %s: retry, %s again", ep.id, job)
    return await _episode_out(session, ep)


@router.post("/episodes/{episode_id}/redownload")
async def redownload_episode(episode_id: int, session: AsyncSession = Depends(get_session)):
    from app.services import downloads
    ep = await _episode(session, episode_id)
    log.info("ep %s: download again", ep.id)
    if ep.anime_season_release_id is None:
        ep.anime_episode_state_code = "wanted"
        season = await _season(session, ep.anime_season_id)
        queued = await matcher.choose_releases(session, season)
        await session.commit()
        if ep.id in queued or ep.anime_season_release_id:
            await downloads.start_download(session, ep)
        return await _episode_out(session, ep)
    await downloads.start_download(session, ep)
    return await _episode_out(session, ep)

