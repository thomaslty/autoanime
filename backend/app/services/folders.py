"""Unmatched folders: the folders in /media no show in My anime has. Each waits until you match it to a show: code looks for
the id in its name, then for its title on TMDB; the AI names what code can't; your own search wins over both. Nothing is
added by itself, and a folder's files are only read."""
import asyncio
import logging
import re
from dataclasses import dataclass, replace
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.events import hub
from app.models import Anime, AnimeEpisode
from app.services import catalog, library, llm, storage, tmdb
from app.services.library import FoundFile
from app.services.names import normalize
from app.services.tvdb import TvdbSeries

log = logging.getLogger(__name__)
BRACKETS = re.compile(r"[\[【(（][^\]】)）]*[\]】)）]")
# What a release folder says about its video, not its show.
TECH = re.compile(r"\b(?:\d{3,4}p|bd-?rip|web-?dl|web-?rip|blu-?ray|x26[45]|hevc\S*|avc|flac|aac|mkv|mp4|ma10p\S*|s\d{1,2}|tv|group)\b|全集", re.I)
COUNT = re.compile(r"[\d\-~～ ]+(?:tv)?.*", re.I)  # 01-12TV全集
AFTER_TITLE = re.compile(r"\bS\d{1,2}\b|\b\d{3,4}p\b|第\s*[一二三四五六七八九十\d]+\s*[季期]|全集", re.I)

waiting = 0  # how many folders wait for you, for the sidebar: the scan, the page and Match each count them again


@dataclass(frozen=True)
class UnmatchedFolder:
    path: Path
    files: list[FoundFile]


async def unmatched(session: AsyncSession, listed: dict[Path, list[FoundFile]] | None = None) -> list[UnmatchedFolder]:
    """Every folder with a video that no show has: by `library_folder`, by a file of it inside, or by the id in its name.
    `listed`: what the scan has just read. Raises StorageUnreachable while /media is away."""
    shows = (await session.execute(select(Anime.library_folder, Anime.tvdb_id, Anime.tmdb_id))).all()
    known = (await session.scalars(select(AnimeEpisode.file_path).where(AnimeEpisode.file_path.is_not(None)))).all()
    has = {Path(s.library_folder) for s in shows} | {library.folder_in_media(p) for p in known}
    ids = {("tvdb", s.tvdb_id) for s in shows} | {("tmdb", s.tmdb_id) for s in shows}

    def free(folders) -> list[Path]:
        return [f for f in folders if f not in has and library.folder_id(f.name) not in ids]

    if listed is None:
        await storage.need_media(session)
        try:
            listed = await asyncio.to_thread(lambda: {f: library.show_files(f) for f in free(library.show_folders())})
        except OSError as e:
            raise await storage.unreadable(e) from e
    out = [UnmatchedFolder(f, listed[f]) for f in free(listed) if listed[f]]
    _count(len(out))
    return out


def _count(n: int) -> None:
    global waiting
    if n != waiting:
        waiting = n
        hub.publish("folders.updated", {"count": n})


async def one(session: AsyncSession, name: str) -> UnmatchedFolder | None:
    """The folder with this name on the list; anything else, like `../`, is none."""
    return next((f for f in await unmatched(session) if f.path.name == name), None)


def title_of(name: str) -> str:
    """The show's title in a folder's name: `[DBD-Raws][命运 外典][01-12TV全集]` → `命运 外典`."""
    plain = library.name_and_year(name)[0]
    title = BRACKETS.sub(" ", plain).strip()
    if not title:  # all in brackets: the first one after the group that is not about the video
        parts = re.findall(r"[\[【]([^\]】]*)[\]】]", plain)
        title = next((p for p in (parts[1:] or parts) if not TECH.search(p) and not COUNT.fullmatch(p)), "")
    if " " not in title and title.count(".") >= 2:
        title = title.replace(".", " ")
    return AFTER_TITLE.split(title)[0].strip(" -_.")


def with_id(show: tmdb.TmdbShow, folder: str) -> tmdb.TmdbShow:
    """TMDB has no TheTVDB id for it: the one in the folder's name is its, so its episodes are known."""
    site, number = library.folder_id(folder) or (None, None)
    return replace(show, tvdb_id=number) if site == "tvdb" and not show.tvdb_id else show


async def _search(folder: str, *titles: str) -> list[tmdb.TmdbShow]:
    """The anime TMDB finds under the first title it has any for, three at most, with all their names. Never one with another
    TheTVDB id than the folder's name says: that is another show, like the main series for a spin-off TMDB does not have."""
    site, number = library.folder_id(folder) or (None, None)
    for title in titles:
        if title and (found := [s for s in await tmdb.search(title) if s.animation][:3]):
            shows = [with_id(s, folder) for s in await asyncio.gather(*(tmdb.details(s.tmdb_id) for s in found))]
            if shows := [s for s in shows if site != "tvdb" or s.tvdb_id == number]:
                return shows
    return []


async def by_code(name: str) -> tuple[str | None, bool, list[tmdb.TmdbShow]]:
    """(how: `id`, `title` or None, sure, the shows). Sure with an id TMDB knows, or when the title is exactly a name of
    one show, of the folder's year when it says one."""
    if found := library.folder_id(name):
        site, number = found
        tmdb_id = number if site == "tmdb" else await tmdb.find_by_tvdb(number)
        if tmdb_id:
            return "id", True, [await tmdb.details(tmdb_id)]
    title, year = title_of(name), library.name_and_year(name)[1]
    shows = await _search(name, title)
    exact = [s for s in shows if normalize(title) in {normalize(n) for n in (s.name_zh, s.name_original, s.name_en, *s.alt_titles) if n}
             and year in (None, s.first_air_year)]
    return ("title" if shows else None), len(exact) == 1, exact if len(exact) == 1 else shows


async def by_ai(session: AsyncSession, folder: UnmatchedFolder) -> tuple[str, llm.FolderGuess | None, list[tmdb.TmdbShow]]:
    """(`answered`, `silent` or `off`, what the AI said, the shows TMDB has under that name)."""
    if not await llm.ai_on(session):
        return "off", None, []
    guess = await llm.folder_show(folder.path.name, [f.path.name for f in folder.files])
    shows = await _search(folder.path.name, guess.name_ja, guess.name_en) if guess else []
    return ("answered" if shows else "silent"), guess, shows


async def match(session: AsyncSession, folder: UnmatchedFolder, anime: Anime, series: TvdbSeries | None, season_number: int | None) -> dict:
    """Give the folder's files to the show. `season_number`: the season of the files that don't say theirs, or say one the
    show does not have. A show with no folder in /media takes this one as its own when its name says it is the show's; a
    release folder only keeps its files, and the next download gets a folder named the Sonarr way."""
    own = Path(anime.library_folder)
    await catalog.folders_for(session, anime, await asyncio.to_thread(lambda: [f for f in (own, folder.path) if f.is_dir()]))
    seasons = {0, *(series.season_numbers if series else [])}
    files = [replace(f, season=season_number) if season_number is not None and f.season not in seasons else f for f in folder.files]
    placed = await catalog.place_files(session, anime, files, series=series)
    linked = await catalog.take_files(session, anime, files, series=series)
    mine = {str(f.path) for f in files}
    log.info("folder %s: matched to show %s %s, %d episodes linked", folder.path.name, anime.id, anime.name_zh, len(linked))
    return {"linked": len(linked), "unread": sum(1 for f in files if f.path not in placed),
            "alreadyHad": len({ep.id for eps in placed.values() for ep in eps if ep.file_path not in mine})}
