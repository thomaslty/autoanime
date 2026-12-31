"""Settings (keys from .env are shown read-only) and the subgroup priority list."""
import logging
import re
import time
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.shapes import ApiError, iso, library_offline
from app.config import get_settings
from app.db import get_session
from app.events import hub
from app.models import AnimeEpisode, AnimeSeasonRelease, Subgroup
from app.api.library import ScheduleSyncIn
from app.services import bangumi, jellyfin, jellyfin_fix, llm, media_tools, schedule, settings_row, storage, subgroups, titles, tmdb
from app.services.engine import engine

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)


def settings_json(s) -> dict:
    env = get_settings()
    return {
        "language": s.ui_language_code, "titleLanguage": s.title_language_code,
        "lateNight": "next_day" if s.late_night_as_next_day else "same_night",
        "paths": {"downloads": str(env.downloads_dir), "library": str(env.library_dir)},
        "engine": {"listenPort": s.listen_port, "maxActiveDownloads": s.max_active_downloads,
                   "downloadLimitKbps": s.download_limit_kbps, "uploadLimitKbps": s.upload_limit_kbps},
        "seeding": {"ratio": float(s.seeding_ratio), "days": s.seeding_days},
        "rss": {"resolution": s.preferred_resolution, "intervalMinutes": s.feed_interval_minutes,
                "traditionalFirst": s.prefer_traditional, "preferAvc": s.prefer_avc},
        "metadata": {"tmdbApiKeySet": bool(env.tmdb_api_key), "tvdbApiKeySet": bool(env.tvdb_api_key), "tmdbLanguage": "zh-TW",
                     "bangumiUserAgent": "AutoAnime/2.0"},
        "llm": {"enabled": s.llm_enabled and env.llm_configured, "configured": env.llm_configured, "baseUrl": env.llm_base_url,
                "model": env.llm_model, "apiKeySet": bool(env.llm_api_key), "onlyWhenUnsure": True,
                "uses": {"verifyCandidates": True, "parseTitles": True, "checkMatch": True, "subtitleFrames": True,
                         "readCollections": True}},
        "media": {"font": {"name": env.font_name, "file": media_tools.font_file()},
                  "zhconvert": {"url": env.zhconvert_url, "converter": "Taiwan"},
                  "video": {"encoder": "libx264", "pixelFormat": "yuv420p", "crf": 23, "preset": "medium", "audio": "aac", "container": "mp4"},
                  "convertWorkers": 1},
        "jellyfin": {"url": env.jellyfin_url, "apiKeySet": bool(env.jellyfin_api_key), "libraryId": s.jellyfin_library_id,
                     "reloadGapSeconds": env.jellyfin_reload_gap_seconds},
    }


@router.get("/settings")
async def get_settings_route(session: AsyncSession = Depends(get_session)):
    return settings_json(await settings_row.load(session))


@router.patch("/settings")
async def update_settings(patch: dict, session: AsyncSession = Depends(get_session)):
    s = await settings_row.load(session)
    before = settings_json(s)
    if patch.get("language") in ("en", "zh-TW"):
        s.ui_language_code = patch["language"]
    if patch.get("titleLanguage") in ("zh-TW", "ja", "en"):
        s.title_language_code = patch["titleLanguage"]
    if patch.get("lateNight") in ("same_night", "next_day"):
        s.late_night_as_next_day = patch["lateNight"] == "next_day"
    e = patch.get("engine") or {}
    for key, col in (("listenPort", "listen_port"), ("maxActiveDownloads", "max_active_downloads"),
                     ("downloadLimitKbps", "download_limit_kbps"), ("uploadLimitKbps", "upload_limit_kbps")):
        if isinstance(e.get(key), int) and e[key] >= 0:
            setattr(s, col, e[key])
    sd = patch.get("seeding") or {}
    if isinstance(sd.get("ratio"), (int, float)) and sd["ratio"] >= 0:
        s.seeding_ratio = Decimal(str(sd["ratio"]))
    if isinstance(sd.get("days"), int) and sd["days"] >= 0:
        s.seeding_days = sd["days"]
    r = patch.get("rss") or {}
    if isinstance(r.get("intervalMinutes"), int) and r["intervalMinutes"] >= 5:
        s.feed_interval_minutes = r["intervalMinutes"]
    if r.get("resolution") in ("2160P", "1080P", "720P"):
        s.preferred_resolution = r["resolution"]
    for key, col in (("traditionalFirst", "prefer_traditional"), ("preferAvc", "prefer_avc")):
        if isinstance(r.get(key), bool):
            setattr(s, col, r[key])
    if isinstance((patch.get("llm") or {}).get("enabled"), bool):
        s.llm_enabled = patch["llm"]["enabled"]
    jf = patch.get("jellyfin")
    if isinstance(jf, dict) and "libraryId" in jf:
        library_id = jf["libraryId"]
        if library_id is None or (isinstance(library_id, str) and re.fullmatch(r"[0-9a-f]{32}", library_id)):
            s.jellyfin_library_id = library_id  # Jellyfin's ItemId only: it goes into the reload's address
    await session.commit()
    engine.apply_limits(s.max_active_downloads, s.download_limit_kbps, s.upload_limit_kbps)
    out = settings_json(s)
    log.info("settings saved: %s", {k: v for k, v in out.items() if v != before.get(k)} or "nothing changed")
    hub.publish("settings.updated", out)
    return out


@router.post("/settings/test-llm")
async def test_llm():
    if not get_settings().llm_configured:
        raise ApiError("llm_not_configured")
    try:
        return await llm.ping()
    except Exception:
        raise ApiError("llm_unreachable", 502)


@router.post("/settings/test-media")
async def test_media():
    """ffmpeg with libx264 and the subtitles filter, the prepared font, and 繁化姬: each on its own."""
    import asyncio
    from app.services import zhconvert
    tools, font = await asyncio.to_thread(media_tools.ffmpeg), media_tools.font_file()
    return {"ffmpeg": tools, "font": {"ok": font is not None, "name": get_settings().font_name, "file": font},
            "zhconvert": await zhconvert.ping()}


@router.post("/settings/test-tmdb")
async def test_tmdb_key():
    import time
    started = time.monotonic()
    try:
        await tmdb.search("葬送的芙莉蓮")
    except tmdb.TmdbError:
        raise ApiError("tmdb_unreachable", 502)
    return {"ok": True, "latencyMs": int((time.monotonic() - started) * 1000)}


@router.post("/settings/test-schedule-source")
async def test_schedule_source(body: ScheduleSyncIn):
    """One read of a Schedule site, nothing saved: how many shows (bgm.tv, bangumi-data), seasons (acgsecrets) or titles
    this quarter (syoboi) it lists."""
    if body.site is None:
        raise ApiError("not_found", 404)
    try:
        return await schedule.probe(body.site)
    except bangumi.BangumiError as e:
        raise ApiError(e.code, 502)


class PathIn(BaseModel):
    path: str


@router.post("/settings/check-path")
async def check_path(body: PathIn, session: AsyncSession = Depends(get_session)):
    import os
    env = get_settings()
    allowed = {str(env.library_dir), str(env.downloads_dir)}
    if body.path not in allowed:
        raise ApiError("not_found", 404)
    if body.path == str(env.library_dir) and await library_offline(session):
        return {"ok": False, "readable": False, "writable": False, "code": "library_unreachable"}
    readable, writable = os.access(body.path, os.R_OK), os.access(body.path, os.W_OK)
    usage = await storage.usage("media" if body.path == str(env.library_dir) else "downloads") or {}
    return {"ok": readable and writable, "readable": readable, "writable": writable, **usage}


# --- subgroups ----------------------------------------------------------------------

async def subgroups_json(session: AsyncSession) -> list[dict]:
    groups = await subgroups.ordered(session)
    stats = dict((await session.execute(
        select(AnimeSeasonRelease.subgroup_id, func.count()).join(AnimeEpisode, AnimeEpisode.anime_season_release_id == AnimeSeasonRelease.id)
        .where(AnimeEpisode.anime_episode_state_code == "in_library").group_by(AnimeSeasonRelease.subgroup_id))).all())
    last = dict((await session.execute(
        select(AnimeSeasonRelease.subgroup_id, func.max(AnimeEpisode.updated_time)).join(AnimeEpisode, AnimeEpisode.anime_season_release_id == AnimeSeasonRelease.id)
        .where(AnimeEpisode.anime_episode_state_code == "in_library").group_by(AnimeSeasonRelease.subgroup_id))).all())
    return [{"id": g.id, "name": g.name or f"dmhy team {g.dmhy_team_id}", "pattern": g.name_pattern or "", "teamId": g.dmhy_team_id,
             "source": g.subgroup_source_code, "confirmed": g.subgroup_source_code == "learned", "downloads": stats.get(g.id, 0),
             "lastUsedAt": iso(last.get(g.id)), "languages": [g.language_label] if g.language_label else [],
             "sample": g.sample_title or "", "needsName": g.name is None} for g in groups]


@router.get("/subgroups")
async def list_subgroups(session: AsyncSession = Depends(get_session)):
    return await subgroups_json(session)


class OrderIn(BaseModel):
    ids: list[int]


@router.put("/subgroups/order")
async def reorder_subgroups(body: OrderIn, session: AsyncSession = Depends(get_session)):
    groups = {g.id: g for g in await subgroups.ordered(session)}
    ordered = [i for i in body.ids if i in groups] + [i for i in groups if i not in body.ids]
    for pos, gid in enumerate(ordered, 1):
        groups[gid].position = pos
    await session.commit()
    log.info("subgroups in order %s", ordered)
    return await subgroups_json(session)


class SubgroupIn(BaseModel):
    id: int | None = None
    name: str | None = None
    pattern: str | None = None
    teamId: int | None = None
    languages: list[str] | None = None


def _check_pattern(pattern: str | None) -> None:
    if pattern:
        try:
            re.compile(pattern)
        except re.error:
            raise ApiError("invalid_pattern")


@router.post("/subgroups")
async def add_subgroup(body: SubgroupIn, session: AsyncSession = Depends(get_session)):
    _check_pattern(body.pattern)
    if not (body.name or body.teamId):
        raise ApiError("invalid_pattern")
    await subgroups.add(session, name=body.name, pattern=body.pattern, team_id=body.teamId, language=(body.languages or [None])[0])
    await session.commit()
    log.info("subgroup added: %s, team %s, pattern %s", body.name, body.teamId, body.pattern)
    return await subgroups_json(session)


@router.patch("/subgroups/{group_id}")
async def update_subgroup(group_id: int, body: SubgroupIn, session: AsyncSession = Depends(get_session)):
    g = await session.get(Subgroup, group_id)
    if g is None:
        raise ApiError("not_found", 404)
    _check_pattern(body.pattern)
    if body.name is not None:
        g.name = body.name or None
    if body.pattern is not None:
        g.name_pattern = body.pattern or None
    if body.teamId is not None:
        g.dmhy_team_id = body.teamId or None
    if body.languages is not None:
        g.language_label = (body.languages or [None])[0]
    await session.commit()
    log.info("subgroup %s changed: %s", g.id, body.model_dump(exclude_none=True))
    return await subgroups_json(session)


@router.delete("/subgroups/{group_id}")
async def delete_subgroup(group_id: int, session: AsyncSession = Depends(get_session)):
    g = await session.get(Subgroup, group_id)
    if g is not None:
        await session.delete(g)
        await session.commit()
        log.info("subgroup %s removed: %s", group_id, g.name)
    return await subgroups_json(session)


class PatternIn(BaseModel):
    pattern: str


@router.post("/subgroups/test-pattern")
async def test_subgroup_pattern(body: PatternIn, session: AsyncSession = Depends(get_session)):
    _check_pattern(body.pattern)
    rx = re.compile(body.pattern)
    sample = [g.sample_title for g in await subgroups.ordered(session) if g.sample_title]
    recent = (await session.scalars(select(AnimeSeasonRelease.title).order_by(AnimeSeasonRelease.published_time.desc()).limit(30))).all()
    seen, out = set(), []
    for t in [*recent, *sample]:
        if t not in seen:
            seen.add(t)
            out.append({"title": t, "matched": bool(rx.search(titles.strip_repost(t)))})
    return out


def _jellyfin_error(e: jellyfin.JellyfinError) -> HTTPException:
    """{code, detail} like ApiError, whose own `status` argument is the HTTP status, so it cannot carry Jellyfin's."""
    return HTTPException(status_code=502, detail={"code": e.code, "detail": {"status": e.status}})


@router.get("/settings/jellyfin-libraries")
async def jellyfin_libraries():
    if not get_settings().jellyfin_configured:
        raise ApiError("jellyfin_not_configured")
    try:
        return await jellyfin.libraries()
    except jellyfin.JellyfinError as e:
        raise _jellyfin_error(e)


@router.post("/settings/test-jellyfin")
async def test_jellyfin():
    if not get_settings().jellyfin_configured:
        raise ApiError("jellyfin_not_configured")
    started = time.monotonic()
    try:
        info = await jellyfin.server_info()
    except jellyfin.JellyfinError as e:
        raise _jellyfin_error(e)
    return {"ok": True, **info, "latencyMs": int((time.monotonic() - started) * 1000)}


@router.get("/settings/one-time-fixes")
async def one_time_fixes(session: AsyncSession = Depends(get_session)):
    return [await jellyfin_fix.status(session)]


@router.post("/settings/one-time-fixes/jellyfin")
async def start_jellyfin_fix(session: AsyncSession = Depends(get_session)):
    try:
        return await jellyfin_fix.start(session)
    except (jellyfin_fix.NotConfigured, jellyfin_fix.NoLibrary) as e:
        raise ApiError(e.code)
    except jellyfin.JellyfinError as e:
        raise _jellyfin_error(e)
