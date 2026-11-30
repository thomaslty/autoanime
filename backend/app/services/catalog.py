"""Shows, seasons and episodes in the database, built from TMDB and TheTVDB."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Anime, AnimeEpisode, AnimeSeason, BangumiSubject
from app.services import library
from app.services.tvdb import TvdbEpisode


def today() -> date:
    return date.today()


def initial_state(air_date: date | None) -> str:
    return "wanted" if air_date and air_date <= today() else "not_aired"


async def ensure_anime(session: AsyncSession, *, tmdb_id: int, tvdb_id: int | None, name_zh: str, name_original: str,
                       name_en: str | None, year: int | None, overview: str = "", poster_url: str | None = None,
                       status: str = "continuing", folder: str | None = None) -> Anime:
    anime = await session.scalar(select(Anime).where(Anime.tmdb_id == tmdb_id))
    if anime:
        return anime
    if folder is None:
        name = name_en or name_original or name_zh
        folder = str(get_settings().library_dir / library.folder_name(name, year, tvdb_id, tmdb_id))
    anime = Anime(tmdb_id=tmdb_id, tvdb_id=tvdb_id, name_zh=name_zh, name_original=name_original, name_en=name_en,
                  first_air_year=year or today().year, overview=overview, poster_url=poster_url,
                  anime_status_code=status, library_folder=folder)
    session.add(anime)
    await session.flush()
    return anime


async def ensure_season(session: AsyncSession, anime: Anime, number: int, episodes: list[TvdbEpisode], *,
                        mode: str = "auto", offset: int = 0, bangumi_id: int | None = None) -> AnimeSeason:
    season = await session.scalar(select(AnimeSeason).where(AnimeSeason.anime_id == anime.id, AnimeSeason.season_number == number))
    if bangumi_id and await session.get(BangumiSubject, bangumi_id) is None:
        bangumi_id = None  # a show the Schedule page never stored: no link rather than a broken one
    if season is None:
        season = AnimeSeason(anime_id=anime.id, season_number=number, download_mode_code=mode, episode_offset=offset,
                             bangumi_subject_id=bangumi_id)
        session.add(season)
        await session.flush()
    else:
        season.download_mode_code = mode
        season.episode_offset = offset
        if bangumi_id:
            season.bangumi_subject_id = bangumi_id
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
