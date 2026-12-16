"""Shows, seasons and episodes in the database, built from TMDB and TheTVDB."""
import asyncio
import logging
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    Anime, AnimeAlias, AnimeEpisode, AnimeEpisodeMedia, AnimeSeason, AnimeSeasonRelease, AnimeTvdbSeason, CollectionFile,
)
from app.services import library, storage, tvdb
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


def _earlier(series: TvdbSeries, number: int) -> int:
    """How many episodes TheTVDB has in the seasons before this one."""
    return sum(len(series.season(n)) for n in series.season_numbers if 0 < n < number)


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
            season.previous_episode_count = _earlier(series, season.season_number)
    anime.last_fetched_time = datetime.now(timezone.utc)
    await session.flush()


# --- files already in /media -----------------------------------------------------------------------------------------

# An episode in one of these turns In library when its file is there. One on its way (queued, downloading, converting…) is
# left alone, and one In library keeps the file it has.
TAKEABLE = ("not_aired", "wanted", "available", "removed", "skipped", "failed")


def folder_of(anime: Anime, names: list[str], folders: list[Path]) -> Path | None:
    """The show's folder in /media: its own, else the one with its id, else one with no id named exactly like the show."""
    own = Path(anime.library_folder)
    if own in folders:
        return own
    ids = {("tvdb", anime.tvdb_id), ("tmdb", anime.tmdb_id)}
    if same_id := next((f for f in folders if library.folder_id(f.name) in ids), None):
        return same_id
    exact = {library.sonarr_clean(n).casefold() for n in names if n}
    for f in folders:
        title, year = library.name_and_year(f.name)
        if not library.folder_id(f.name) and title.casefold() in exact and year in (None, anime.first_air_year):
            return f
    return None


async def folders_for(session: AsyncSession, anime: Anime, folders: list[Path]) -> list[Path]:
    """The folders to read for a show: its own, which `library_folder` follows so a download lands beside your files, and
    any other one a known file of it is in."""
    aliases = (await session.scalars(select(AnimeAlias.name).where(AnimeAlias.anime_id == anime.id))).all()
    others = set((await session.scalars(select(Anime.library_folder).where(Anime.id != anime.id))).all())
    folder = folder_of(anime, [anime.name_zh, anime.name_original, anime.name_en, *aliases], [f for f in folders if str(f) not in others])
    if folder and str(folder) != anime.library_folder:
        log.info("show %s: its folder is %s, not %s", anime.id, folder, anime.library_folder)
        anime.library_folder = str(folder)
    known = (await session.scalars(select(AnimeEpisode.file_path).join(AnimeSeason).where(
        AnimeSeason.anime_id == anime.id, AnimeEpisode.file_path.is_not(None)))).all()
    return [f for f in folders if f == folder or any(Path(p).is_relative_to(f) for p in known)]


def _number(f: library.FoundFile, n: int, listed: set[int], previous: int) -> int | None:
    """The season's own number: `- 29` after 28 earlier episodes is E01. S02E29 says what it means."""
    return n if n in listed else n - previous if not f.coded and n - previous in listed else None


async def take_files(session: AsyncSession, anime: Anime, found: list[library.FoundFile], *, series: TvdbSeries | None = None,
                     season_number: int | None = None) -> list[int]:
    """Every episode without a file that has one in `found` is In library. Returns those episodes. A season with files that
    nobody tracks is tracked in manual mode. `season_number`: the season of the files that don't say theirs; without it they
    follow the known files beside them. The files are only read."""
    seasons = {s.season_number: s for s in (await session.scalars(select(AnimeSeason).where(AnimeSeason.anime_id == anime.id))).all()}
    known = (await session.execute(select(AnimeEpisode.file_path, AnimeSeason.season_number).join(AnimeSeason).where(
        AnimeSeason.anime_id == anime.id, AnimeEpisode.file_path.is_not(None)))).all()
    beside: dict[Path, set[int]] = {}
    for path, number in known:
        beside.setdefault(Path(path).parent, set()).add(number)
    known_paths = {path for path, _ in known}

    by_season: dict[int, list[library.FoundFile]] = {}
    for f in found:
        near = beside.get(f.path.parent, set())
        number = f.season if f.season is not None else season_number if season_number is not None else next(iter(near)) if len(near) == 1 else None
        # a known file named another way was placed before, maybe by you: it is never read as a second episode
        if number is not None and f.episodes and (f.coded or str(f.path) not in known_paths):
            by_season.setdefault(number, []).append(f)

    if untracked := set(by_season) - set(seasons):
        if series is None and anime.tvdb_id and await session.scalar(select(AnimeTvdbSeason.id).where(
                AnimeTvdbSeason.anime_id == anime.id, AnimeTvdbSeason.season_number.in_(untracked)).limit(1)):
            try:
                series = await tvdb.series(anime.tvdb_id)
            except tvdb.TvdbError as e:
                log.warning("show %s: files of season %s wait for TheTVDB: %s", anime.id, sorted(untracked), type(e.__cause__).__name__)
        for number in sorted(untracked) if series else ():
            listed, previous = {e.number for e in series.season(number)}, _earlier(series, number)
            if any(_number(f, n, listed, previous) is not None for f in by_season[number] for n in f.episodes):
                season = seasons[number] = await ensure_season(session, anime, number, series.season(number), mode="manual")
                season.previous_episode_count = previous

    placed: dict[int, Path] = {}
    for number, files in by_season.items():
        if number not in seasons:
            continue
        rows = dict((await session.execute(select(AnimeEpisode.episode_number, AnimeEpisode).where(
            AnimeEpisode.anime_season_id == seasons[number].id))).all())
        for f in sorted(files, key=lambda f: not f.coded):
            for n in f.episodes:
                ep = rows.get(_number(f, n, set(rows), seasons[number].previous_episode_count))
                if ep is not None and ep.anime_episode_state_code in TAKEABLE:
                    placed.setdefault(ep.id, f.path)
    if not placed:
        return []
    sizes = await asyncio.to_thread(lambda: {i: library.size_of(p) for i, p in placed.items()})
    # read again under a lock: a download may have started while the files were looked at
    taken = (await session.scalars(select(AnimeEpisode).where(
        AnimeEpisode.id.in_([i for i, size in sizes.items() if size is not None]), AnimeEpisode.anime_episode_state_code.in_(TAKEABLE))
        .with_for_update().execution_options(populate_existing=True))).all()
    for ep in taken:
        ep.anime_episode_state_code, ep.file_path, ep.file_size_bytes = "in_library", str(placed[ep.id]), sizes[ep.id]
        ep.anime_season_release_id = None  # the file is yours, not the release it was offered
        log.info("ep %s: in library, its file was already there: %s", ep.id, ep.file_path)
    ids = [ep.id for ep in taken]
    await session.execute(delete(AnimeEpisodeMedia).where(AnimeEpisodeMedia.anime_episode_id.in_(ids)))
    await session.execute(update(CollectionFile).where(CollectionFile.anime_episode_id.in_(ids)).values(anime_episode_id=None))
    await session.flush()
    return ids


async def look_for_files(session: AsyncSession, anime: Anime, *, series: TvdbSeries | None = None) -> list[int]:
    """Look in the show's folder in /media and link what is there. Raises StorageUnreachable while /media is away: what you
    have is then unknown, never "nothing"."""
    if reason := await storage.probe_media(session):
        await storage.report("media", reason)
        raise storage.StorageUnreachable("media", reason)
    try:
        folders = await folders_for(session, anime, await asyncio.to_thread(library.show_folders))
        found = await asyncio.to_thread(lambda: [f for folder in folders for f in library.show_files(folder)])
        return await take_files(session, anime, found, series=series)
    except OSError as e:
        raise await storage.lost(e) or storage.StorageUnreachable("media", storage.describe(e)) from e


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
        old = library.episode_path(anime.library_folder, season.season_number, [ep.episode_number], [None], quality, ext)
        if str(old) == ep.file_path:
            due.append((ep, old, library.episode_path(anime.library_folder, season.season_number, [ep.episode_number], [ep.title], quality, ext)))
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
