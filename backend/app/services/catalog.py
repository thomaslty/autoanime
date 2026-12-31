"""Shows, seasons and episodes in the database, built from TMDB and TheTVDB."""
import asyncio
import logging
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Anime, AnimeAlias, AnimeEpisode, AnimeSeason, AnimeSeasonRelease, AnimeTvdbSeason
from app.services import library
from app.services.tmdb import TmdbShow
from app.services.tvdb import TvdbEpisode, TvdbSeries

log = logging.getLogger(__name__)


def today() -> date:
    return date.today()


def initial_state(air_date: date | None) -> str:
    return "wanted" if air_date and air_date <= today() else "not_aired"


async def ensure_anime(session: AsyncSession, *, tmdb_id: int, tvdb_id: int | None, name_zh: str, name_original: str,
                       name_en: str | None, year: int | None, overview: str = "", poster_url: str | None = None,
                       status: str = "continuing", folder: str | None = None, other_names: list[str] = ()) -> Anime:
    anime = await session.scalar(select(Anime).where(Anime.tmdb_id == tmdb_id))
    if anime:
        return anime
    if folder is None:
        name = await asyncio.to_thread(library.folder_title, name_en, list(other_names), name_original or name_zh)
        folder = str(get_settings().library_dir / library.folder_name(name, year, tvdb_id, tmdb_id))
    anime = Anime(tmdb_id=tmdb_id, tvdb_id=tvdb_id, name_zh=name_zh, name_original=name_original, name_en=name_en,
                  first_air_year=year or today().year, overview=overview, poster_url=poster_url,
                  anime_status_code=status, library_folder=folder)
    session.add(anime)
    await session.flush()
    return anime


async def ensure_season(session: AsyncSession, anime: Anime, number: int, episodes: list[TvdbEpisode], *,
                        mode: str = "auto", offset: int = 0) -> AnimeSeason:
    season = await session.scalar(select(AnimeSeason).where(AnimeSeason.anime_id == anime.id, AnimeSeason.season_number == number))
    if season is None:
        season = AnimeSeason(anime_id=anime.id, season_number=number, download_mode_code=mode, episode_offset=offset)
        session.add(season)
        await session.flush()
    else:
        season.download_mode_code = mode
        season.episode_offset = offset
    await refresh_episodes(session, season, episodes)
    return season


async def refresh_episodes(session: AsyncSession, season: AnimeSeason, episodes: list[TvdbEpisode]) -> None:
    """Add episodes TheTVDB has and we lack; keep titles and dates current. Never changes a state you set."""
    existing = {e.episode_number: e for e in (await session.scalars(
        select(AnimeEpisode).where(AnimeEpisode.anime_season_id == season.id))).all()}
    for tv in episodes:
        ep = existing.get(tv.number)
        if ep is None:
            session.add(AnimeEpisode(anime_season_id=season.id, episode_number=tv.number, title=tv.title,
                                     air_date=tv.air_date, anime_episode_state_code=initial_state(tv.air_date)))
        else:
            ep.title = tv.title or ep.title
            ep.air_date = tv.air_date or ep.air_date
    await session.flush()


async def refresh_anime(session: AsyncSession, anime: Anime, show: TmdbShow, series: TvdbSeries | None) -> None:
    """Bring a show up to date from TMDB and TheTVDB: names, overview, poster, status, other names, the seasons TheTVDB
    lists, and every tracked season's episodes and earlier-episode count. A value a site leaves blank never erases ours; a
    Chinese name you set stays."""
    anime.name_original = show.name_original or anime.name_original
    anime.overview = show.overview or anime.overview
    anime.poster_url = show.poster_url or anime.poster_url
    anime.tvdb_id = anime.tvdb_id or show.tvdb_id
    if show.name_zh and not anime.name_zh_set_by_user:
        anime.name_zh = show.name_zh
    anime.name_en = (series.name_en if series else None) or show.name_en or anime.name_en
    if series:
        anime.anime_status_code = series.status
    # TheTVDB's names first, then TMDB's, in the sites' order: the finder takes the first romaji name it meets.
    names = list(dict.fromkeys(n.strip() for n in (series.aliases if series else []) + show.alt_titles if n and n.strip()))
    await session.execute(delete(AnimeAlias).where(AnimeAlias.anime_id == anime.id, AnimeAlias.name.not_in(names)))
    have = set((await session.scalars(select(AnimeAlias.name).where(AnimeAlias.anime_id == anime.id))).all())
    session.add_all(AnimeAlias(anime_id=anime.id, name=n) for n in names if n not in have)
    if series and series.season_numbers:
        # TheTVDB's season list, tracked or not; a season it no longer lists goes. A series with no episodes yet keeps ours.
        numbers = series.season_numbers
        await session.execute(delete(AnimeTvdbSeason).where(AnimeTvdbSeason.anime_id == anime.id, AnimeTvdbSeason.season_number.not_in(numbers)))
        saved = {t.season_number: t for t in (await session.scalars(select(AnimeTvdbSeason).where(AnimeTvdbSeason.anime_id == anime.id))).all()}
        for n in numbers:
            row = saved.get(n) or AnimeTvdbSeason(anime_id=anime.id, season_number=n)
            row.episode_count = len(series.season(n))
            row.first_air_date = min((e.air_date for e in series.season(n) if e.air_date), default=None)
            session.add(row)
    if series:
        for season in (await session.scalars(select(AnimeSeason).where(AnimeSeason.anime_id == anime.id))).all():
            await refresh_episodes(session, season, series.season(season.season_number))
            season.previous_episode_count = sum(len(series.season(n)) for n in series.season_numbers if 0 < n < season.season_number)
    anime.last_fetched_time = datetime.now(timezone.utc)
    await session.flush()


async def rename_tba_files(session: AsyncSession, anime_id: int) -> list[int]:
    """A library file the app named with TBA gets its episode's title once TheTVDB has one, the way Sonarr names it.
    A file with any other name, like one Sonarr named before the first-start import, stays as it is; so does everything
    while /media is away. Returns the renamed episodes."""
    rows = (await session.execute(
        select(AnimeEpisode, AnimeSeason, Anime, AnimeSeasonRelease).join(AnimeSeason, AnimeEpisode.anime_season_id == AnimeSeason.id)
        .join(Anime, AnimeSeason.anime_id == Anime.id)
        .join(AnimeSeasonRelease, AnimeEpisode.anime_season_release_id == AnimeSeasonRelease.id)
        .where(Anime.id == anime_id, AnimeEpisode.anime_episode_state_code == "in_library",
               AnimeEpisode.title.is_not(None), AnimeEpisode.file_path.is_not(None)))).all()
    due = []
    for ep, season, anime, release in rows:
        quality, ext = library.quality_of(release.title), Path(ep.file_path).suffix
        old = Path(ep.file_path)
        # by its end, not its show title: the English name may have come after the file
        if old.name.endswith(f" - S{season.season_number:02d}E{ep.episode_number:02d} - TBA {quality}{ext}"):
            due.append((ep, old, library.episode_path(anime.library_folder, anime.name_en, season.season_number, [ep.episode_number], [ep.title],
                                                      quality, ext)))
    if not due:
        return []
    if not library.root_reachable(expect_files=True):
        log.warning("show %s: %d TBA files keep their names, /media is not reachable", anime_id, len(due))
        return []
    renamed = []
    for ep, old, new in due:
        try:
            moved = await asyncio.to_thread(library.rename_episode_file, str(old), new)
        except library.LibraryUnreachable:
            log.warning("show %s: TBA renames stopped, /media is not reachable", anime_id)
            break
        await session.refresh(ep)  # you may have deleted or replaced the file while it was renamed
        if moved and ep.file_path == str(old):
            ep.file_path = str(new)
            await session.commit()
            renamed.append(ep.id)
    return renamed


async def mark_aired(session: AsyncSession) -> list[int]:
    """not_aired → wanted once the air date has come; one whose release came early is queued in auto mode, available in manual.
    Returns the episodes to download."""
    rows = (await session.execute(select(AnimeEpisode, AnimeSeason.download_mode_code).join(AnimeSeason).where(
        AnimeEpisode.anime_episode_state_code == "not_aired", AnimeEpisode.air_date <= today()))).all()
    queued = []
    for ep, mode in rows:
        if not ep.anime_season_release_id:
            ep.anime_episode_state_code = "wanted"
        elif mode == "auto":
            ep.anime_episode_state_code = "queued"
            queued.append(ep.id)
        else:
            ep.anime_episode_state_code = "available"
    return queued
