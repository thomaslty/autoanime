"""First-start migration, run once: the old AutoAnime tables, then Sonarr (GET only).

Each step writes its data in one transaction, so a failure leaves nothing half done; a failed step retries
60 s later. When both steps are done or skipped, nothing here runs again and `MIGRATE_SONARR_*` is never read.
"""
import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, urlparse

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import SessionLocal
from app.events import hub
from app.models import Anime, AnimeEpisode, AnimeEpisodeEvent, AnimeSeason, AnimeSeasonLink, AnimeSeasonRelease, DataMigrationStep
from app.services import catalog, dmhy, http, library, subgroups, titles, tmdb
from app.services.tvdb import TvdbEpisode

log = logging.getLogger(__name__)

LEGACY_TABLES = ("series", "series_metadata", "series_seasons", "series_episodes", "series_images", "series_alternate_titles",
                 "rss", "rss_item", "rss_config", "downloads", "settings", "download_status", "rss_template")
STEPS = ("autoanime", "sonarr")
FINISHED = ("done", "skipped")
RETRY_AFTER = timedelta(seconds=60)
DOWNLOADED = 3  # the old download_status id

_task: asyncio.Task | None = None
_wake = asyncio.Event()


class StepFailed(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def now() -> datetime:
    return datetime.now(timezone.utc)


# --- running the steps --------------------------------------------------------------

async def _steps(session: AsyncSession) -> dict[str, DataMigrationStep]:
    rows = {s.data_migration_source_code: s for s in (await session.scalars(select(DataMigrationStep))).all()}
    for source in STEPS:
        if source not in rows:
            rows[source] = DataMigrationStep(data_migration_source_code=source, data_migration_state_code="waiting")
            session.add(rows[source])
    await session.flush()
    return rows


async def finished() -> bool:
    async with SessionLocal() as session:
        steps = await _steps(session)
        await session.commit()
        return all(s.data_migration_state_code in FINISHED for s in steps.values())


async def start() -> None:
    """Called on app start: runs the steps in the background until both are done or skipped."""
    global _task
    if await finished():
        return
    if _task is None or _task.done():
        _task = asyncio.create_task(_loop())


async def stop() -> None:
    if _task and not _task.done():
        _task.cancel()
        try:
            await _task
        except (asyncio.CancelledError, Exception):
            pass


async def retry_now() -> None:
    async with SessionLocal() as session:
        for s in (await _steps(session)).values():
            if s.data_migration_state_code == "failed":
                s.next_retry_time = now()
        await session.commit()
    _wake.set()
    await start()


async def _loop() -> None:
    while True:
        wait = await run_pending()
        if wait is None:
            return
        _wake.clear()
        try:
            await asyncio.wait_for(_wake.wait(), timeout=wait)
        except TimeoutError:
            pass


async def run_pending() -> float | None:
    """Run every step that is due, in order. Returns seconds until the next retry, or None when all are finished."""
    for source, run in (("autoanime", import_legacy), ("sonarr", import_sonarr)):
        async with SessionLocal() as session:
            step = (await _steps(session))[source]
            await session.commit()
            state, retry_at = step.data_migration_state_code, step.next_retry_time
        if state in FINISHED:
            continue
        if state == "failed" and retry_at and retry_at > now():
            return (retry_at - now()).total_seconds()
        await _set(source, state="running", error=None, retry_at=None)
        try:
            await run()
        except StepFailed as e:
            log.warning("first start: %s step failed: %s (%s), again in %d min", source, e.code,
                        type(e.__cause__).__name__ if e.__cause__ else "no cause", RETRY_AFTER.total_seconds() // 60)
            await _set(source, state="failed", error=e.code, retry_at=now() + RETRY_AFTER)
            return RETRY_AFTER.total_seconds()
        except Exception:
            log.exception("migration step %s", source)
            code = "legacy_import_failed" if source == "autoanime" else "sonarr_unreachable"
            await _set(source, state="failed", error=code, retry_at=now() + RETRY_AFTER)
            return RETRY_AFTER.total_seconds()
        await publish()
    return None


async def _set(source: str, *, state: str | None = None, error: str | None = "", retry_at: datetime | None | str = "", **counts) -> None:
    """Update one step's row in its own transaction, so the banner shows progress while the data waits to commit."""
    async with SessionLocal() as session:
        step = (await _steps(session))[source]
        if state:
            step.data_migration_state_code = state
        if error != "":
            step.error_reason_code = error
        if retry_at != "":
            step.next_retry_time = retry_at
        for k, v in counts.items():
            setattr(step, k, v)
        await session.commit()
    await publish()


async def publish() -> None:
    from app.api.shapes import migration_json
    async with SessionLocal() as session:
        hub.publish("migration.updated", await migration_json(session))


async def _finish_in(session: AsyncSession, source: str, state: str = "done", **counts) -> None:
    """Mark the step finished inside the data transaction: the record and the data commit together."""
    step = (await _steps(session))[source]
    step.data_migration_state_code, step.error_reason_code, step.next_retry_time = state, None, None
    for k, v in counts.items():
        setattr(step, k, v)


async def drop_legacy_tables() -> None:
    async with SessionLocal() as session:
        for t in LEGACY_TABLES:
            await session.execute(text(f'DROP TABLE IF EXISTS public."legacy_{t}" CASCADE'))
        await session.commit()
    await publish()


# --- TMDB names ---------------------------------------------------------------------

async def _tmdb_names(tmdb_ids: list[int], source: str) -> dict[int, tmdb.TmdbShow]:
    """zh-TW names, posters and overviews, 8 at a time. No TMDB key: the old English titles stay."""
    if not get_settings().tmdb_api_key:
        return {}
    out: dict[int, tmdb.TmdbShow] = {}
    gate = asyncio.Semaphore(8)
    done = 0

    async def one(tmdb_id: int) -> None:
        nonlocal done
        async with gate:
            try:
                out[tmdb_id] = await tmdb.details(tmdb_id)
            except tmdb.TmdbError as e:
                cause = e.__cause__
                if not (isinstance(cause, httpx.HTTPStatusError) and cause.response.status_code == 404):
                    raise StepFailed("tmdb_unreachable") from e
        done += 1
        if done % 10 == 0 or done == len(tmdb_ids):
            await _set(source, shows_done=done)

    await asyncio.gather(*(one(i) for i in tmdb_ids))
    return out


def _folder(path: str | None) -> str | None:
    """The show's Sonarr folder name, under our library root: /homelab/anime/X (2026) [tvdb-1] → /media/X (2026) [tvdb-1]."""
    if not path:
        return None
    return str(get_settings().library_dir / PurePosixPath(path).name)


@dataclass
class Show:
    tmdb_id: int
    tvdb_id: int | None
    title: str
    year: int | None
    ended: bool
    overview: str
    path: str | None


async def _anime_for(session: AsyncSession, show: Show, meta: tmdb.TmdbShow | None) -> tuple[Anime, bool]:
    existing = await session.scalar(select(Anime).where(Anime.tmdb_id == show.tmdb_id))
    if existing:
        return existing, False
    anime = await catalog.ensure_anime(
        session, tmdb_id=show.tmdb_id, tvdb_id=show.tvdb_id, name_zh=(meta.name_zh if meta else None) or show.title,
        name_original=(meta.name_original if meta else None) or show.title, name_en=show.title,
        year=show.year or (meta.first_air_year if meta else None), overview=(meta.overview if meta else None) or show.overview or "",
        poster_url=meta.poster_url if meta else None, status="ended" if show.ended else "continuing", folder=_folder(show.path))
    return anime, True


# --- step 1: the old AutoAnime tables -----------------------------------------------

async def import_legacy() -> None:
    async with SessionLocal() as session:
        present = await session.scalar(text(
            "SELECT to_regclass('public.series') IS NOT NULL AND to_regclass('public.series_metadata') IS NOT NULL "
            "AND to_regclass('public.series_episodes') IS NOT NULL"))
        if not present:
            await _finish_in(session, "autoanime", "done", shows_total=0, shows_done=0)
            await session.commit()
            return
        series = (await session.execute(text(
            "SELECT s.id, s.title, s.overview, s.path, s.rss_config_id, m.tmdb_id, m.tvdb_id, m.year, m.ended "
            "FROM series s JOIN series_metadata m ON m.series_id = s.id WHERE m.tmdb_id IS NOT NULL ORDER BY s.id"))).all()
    await _set("autoanime", shows_total=len(series), shows_done=0)
    names = await _tmdb_names(sorted({s.tmdb_id for s in series}), "autoanime")

    async with SessionLocal() as session:
        q = lambda sql, **p: session.execute(text(sql), p)  # noqa: E731
        seasons = (await q("SELECT id, series_id, season_number, monitored, is_auto_download_enabled, rss_config_id FROM series_seasons ORDER BY series_id, season_number")).all()
        episodes = (await q("SELECT id, series_id, season_number, episode_number, title, air_date, has_file, monitored, rss_item_id FROM series_episodes")).all()
        configs = {c.id: c for c in (await q('SELECT c.id, c.regex, c."offset", c.rss_source_id, r.url FROM rss_config c LEFT JOIN rss r ON r.id = c.rss_source_id')).all()}
        items = {i.id: i for i in (await q("SELECT id, rss_id, title, published_date FROM rss_item")).all()}
        downloads = (await q("SELECT id, torrent_hash, magnet_link, series_episode_id, rss_item_id, download_status_id, name, size, created_at FROM downloads ORDER BY created_at")).all()
        groups = await subgroups.ordered(session)
        added = links = imported = 0
        for s in series:
            anime, new = await _anime_for(session, Show(s.tmdb_id, s.tvdb_id, s.title, s.year, bool(s.ended), s.overview or "", s.path), names.get(s.tmdb_id))
            added += new
            own = [x for x in seasons if x.series_id == s.id]
            last = max((x.season_number for x in own), default=None)
            for ls in own:
                eps = [e for e in episodes if e.series_id == s.id and e.season_number == ls.season_number]
                if not eps:
                    continue
                config = configs.get(ls.rss_config_id or (s.rss_config_id if ls.season_number == last else None))
                season = await catalog.ensure_season(
                    session, anime, ls.season_number,
                    [TvdbEpisode(ls.season_number, e.episode_number, e.title, e.air_date.date() if e.air_date else None) for e in eps],
                    mode="auto" if ls.is_auto_download_enabled else "manual", offset=(config.offset or 0) if config else 0)
                link = await _legacy_link(session, season, config, items, groups) if config else None
                links += link is not None
                rows = {e.episode_number: e for e in (await session.scalars(select(AnimeEpisode).where(AnimeEpisode.anime_season_id == season.id))).all()}
                for e in eps:
                    ep = rows[e.episode_number]
                    mine = [d for d in downloads if d.series_episode_id == e.id]
                    chosen = await _legacy_releases(session, season, ep, e, mine, link, config, items, groups)
                    if e.has_file:
                        ep.anime_episode_state_code = "in_library"
                    elif chosen is not None and chosen.download_status_id == DOWNLOADED:
                        ep.anime_episode_state_code = "removed"  # downloaded once, the file is gone
                    elif chosen is not None:
                        ep.anime_episode_state_code = "available"
                    elif not (e.monitored and ls.monitored):  # Sonarr counts an episode only when its season is monitored too
                        ep.anime_episode_state_code = "skipped"
                    imported += 1
        for t in LEGACY_TABLES:
            await session.execute(text(f'ALTER TABLE IF EXISTS public."{t}" RENAME TO "legacy_{t}"'))
        await _finish_in(session, "autoanime", shows_done=len(series), shows_added=added, shows_updated=len(series) - added,
                         links_imported=links, episodes_imported=imported)
        await session.commit()


async def _legacy_link(session, season, config, items, groups) -> AnimeSeasonLink | None:
    try:
        titles.filter_to_regex(config.regex)
    except titles.FilterError:
        return None
    if not config.url:
        return None
    query = parse_qs(urlparse(config.url).query)
    team_id = int(query["team_id"][0]) if query.get("team_id", [""])[0].isdigit() else None
    sample = next((i.title for i in items.values() if i.rss_id == config.rss_source_id and i.title), "")
    group = subgroups.find(groups, sample, team_id)
    link = AnimeSeasonLink(anime_season_id=season.id, position=1, url=config.url, keyword=query.get("keyword", [""])[0],
                           subgroup_id=group.id if group else None, episode_filter=config.regex)
    session.add(link)
    await session.flush()
    return link


async def _legacy_releases(session, season, ep, legacy_ep, downloads, link, config, items, groups):
    """Every old download of the episode becomes a release; one is chosen (the matched item, else the latest).
    A second download of the same episode stays as an alternative, with an 匯入時合併重複下載 history line."""
    if not downloads:
        return None
    chosen = next((d for d in downloads if d.rss_item_id and d.rss_item_id == legacy_ep.rss_item_id), downloads[-1])
    for d in downloads:
        info_hash = (d.torrent_hash or "").lower() or dmhy.info_hash_of(d.magnet_link)
        if not info_hash:
            continue
        item = items.get(d.rss_item_id)
        title = (item.title if item else None) or d.name or f"magnet {info_hash[:8]}"
        exists = await session.scalar(select(AnimeSeasonRelease).where(
            AnimeSeasonRelease.anime_season_id == season.id, AnimeSeasonRelease.info_hash == info_hash))
        if exists:
            continue
        group = subgroups.find(groups, title)
        release = AnimeSeasonRelease(
            anime_season_id=season.id, anime_episode_id=ep.id, release_source_code="rss",
            anime_season_link_id=link.id if link and item and config and item.rss_id == config.rss_source_id else None,
            subgroup_id=group.id if group else None, title=title, info_hash=info_hash, magnet_uri=d.magnet_link,
            size_bytes=d.size, published_time=(item.published_date if item and item.published_date else d.created_at).replace(tzinfo=timezone.utc),
            rss_episode_number=ep.episode_number + season.episode_offset)
        session.add(release)
        await session.flush()
        if d is chosen:
            ep.anime_season_release_id = release.id
        else:
            session.add(AnimeEpisodeEvent(anime_episode_id=ep.id, anime_episode_event_type_code="imported_duplicate", description=title))
    return chosen


# --- step 2: Sonarr, read only ------------------------------------------------------

async def import_sonarr() -> None:
    env = get_settings()
    if not env.migrate_sonarr_url:
        async with SessionLocal() as session:
            await _finish_in(session, "sonarr", "skipped")
            await session.commit()
        return
    async with httpx.AsyncClient(base_url=env.migrate_sonarr_url.rstrip("/"), headers={"X-Api-Key": env.migrate_sonarr_api_key},
                                 timeout=30, transport=http.LoggingTransport()) as client:
        async def get(path: str, **params):
            try:
                r = await client.get(path, params=params)
                r.raise_for_status()
                return r.json()
            except (httpx.HTTPError, ValueError) as e:
                raise StepFailed("sonarr_unreachable") from e

        series = [s for s in await get("/api/v3/series") if s.get("tmdbId")]
        expect_files = any((s.get("statistics") or {}).get("episodeFileCount") for s in series)
        if not library.root_reachable(expect_files=expect_files):
            raise StepFailed("library_unreachable")
        await _set("sonarr", shows_total=len(series), shows_done=0)
        async with SessionLocal() as session:
            known = set((await session.scalars(select(Anime.tmdb_id))).all())
        names = await _tmdb_names(sorted({s["tmdbId"] for s in series} - known), "sonarr")
        fetched = []
        for n, s in enumerate(series, 1):
            fetched.append((s, await get("/api/v3/episode", seriesId=s["id"]), await get("/api/v3/episodefile", seriesId=s["id"])))
            if n % 10 == 0 or n == len(series):
                await _set("sonarr", shows_done=n)

    async with SessionLocal() as session:
        added = updated = new_episodes = 0
        for s, episodes, files in fetched:
            show = Show(s["tmdbId"], s.get("tvdbId") or None, s["title"], s.get("year"), s.get("status") == "ended", s.get("overview") or "", s.get("path"))
            anime, new = await _anime_for(session, show, names.get(s["tmdbId"]))
            added += new
            updated += not new
            new_episodes += await _sonarr_episodes(session, anime, s, episodes, {f["id"]: f for f in files})
        await _finish_in(session, "sonarr", shows_done=len(fetched), shows_added=added, shows_updated=updated, episodes_imported=new_episodes)
        await session.commit()


def _library_path(anime: Anime, series_path: str | None, file: dict) -> Path:
    """Sonarr's path for a file, moved under our library root: <series path>/Season 01/x.mkv → <library_folder>/Season 01/x.mkv."""
    rel = file.get("relativePath")
    if not rel and series_path and file.get("path", "").startswith(series_path.rstrip("/") + "/"):
        rel = file["path"][len(series_path.rstrip("/")) + 1:]
    return Path(anime.library_folder) / (rel or PurePosixPath(file.get("path", "")).name)


async def _sonarr_episodes(session, anime: Anime, series: dict, episodes: list[dict], files: dict[int, dict]) -> int:
    """Seasons and episodes as Sonarr (TheTVDB) numbers them; an episode is in the library only when its file is on /media."""
    added = 0
    season_monitored = {x["seasonNumber"]: x.get("monitored", True) for x in series.get("seasons") or []}
    for number in sorted({e["seasonNumber"] for e in episodes}):
        eps = [e for e in episodes if e["seasonNumber"] == number]
        season = await session.scalar(select(AnimeSeason).where(AnimeSeason.anime_id == anime.id, AnimeSeason.season_number == number))
        if season is None:
            season = AnimeSeason(anime_id=anime.id, season_number=number, download_mode_code="manual", episode_offset=0)
            session.add(season)
            await session.flush()
        rows = {e.episode_number: e for e in (await session.scalars(select(AnimeEpisode).where(AnimeEpisode.anime_season_id == season.id))).all()}
        for e in eps:
            aired = date.fromisoformat(e["airDate"]) if e.get("airDate") else None
            ep = rows.get(e["episodeNumber"])
            if ep is None:
                ep = AnimeEpisode(anime_season_id=season.id, episode_number=e["episodeNumber"], title=e.get("title"), air_date=aired,
                                  anime_episode_state_code=catalog.initial_state(aired)
                                  if e.get("monitored", True) and season_monitored.get(number, True) else "skipped")
                session.add(ep)
                added += 1
            else:
                ep.title, ep.air_date = e.get("title") or ep.title, aired or ep.air_date
            file = files.get(e.get("episodeFileId") or 0) if e.get("hasFile") else None
            path = _library_path(anime, series.get("path"), file) if file else None
            if path is not None and path.is_file():
                ep.anime_episode_state_code, ep.file_path, ep.file_size_bytes = "in_library", str(path), path.stat().st_size
            elif ep.anime_episode_state_code == "in_library":
                ep.anime_episode_state_code, ep.file_path, ep.file_size_bytes = "removed", None, None
        await session.flush()
    return added
