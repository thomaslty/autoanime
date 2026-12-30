"""Settings → One-time fixes: episodes AutoAnime 1.9.0 and older put in /media that Jellyfin could not read.

Its reload then asked Jellyfin to add new files without reading them, so an episode has no season and number (Season
Unknown), or keeps its file's name as the title. Each show is one job (queue.fix_jellyfin_show), so the fix goes on with
the browser closed and after a restart, and the jobs themselves are the record of how far it is.
"""
import asyncio
import logging
import re
from datetime import datetime, timezone

from sqlalchemy import exists, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AnimeEpisode, CollectionFile
from app.services import jellyfin, settings_row

log = logging.getLogger(__name__)
FILE_NAME = re.compile(r" - S\d+E\d+(?:-E\d+)? - ")  # "Overgeared - S01E12 - Satisfy" is a file's name, not a title
_starting = asyncio.Lock()  # two presses at once start one run


class NoLibrary(jellyfin.JellyfinError):
    code = "jellyfin_no_library"


class NotConfigured(jellyfin.JellyfinError):
    code = "jellyfin_not_configured"


def no_numbers(episode: dict) -> bool:
    return episode.get("ParentIndexNumber") is None or episode.get("IndexNumber") is None


def _place(path: str) -> str:
    """Show folder, season folder and file: the part of a path that is the same in AutoAnime and in Jellyfin."""
    return "/".join(path.split("/")[-3:])


async def broken(session: AsyncSession, parent_id: str) -> list[dict]:
    """The episodes below a library or a show that AutoAnime made, by a release or a Backfill, and Jellyfin did not read."""
    made = {_place(p) for p in await session.scalars(select(AnimeEpisode.file_path).where(
        AnimeEpisode.file_path.is_not(None),
        or_(AnimeEpisode.anime_season_release_id.is_not(None), exists().where(CollectionFile.anime_episode_id == AnimeEpisode.id))))}
    return [e for e in await jellyfin.items(parent_id, "Episode")
            if _place(e.get("Path") or "") in made and (no_numbers(e) or FILE_NAME.search(e.get("Name") or ""))]


async def _left(session: AsyncSession, library_id: str) -> tuple[list[dict], list[dict]]:
    """The episodes not repaired yet, and those that only lack a title in a show already repaired: no metadata site has
    one, like season 2 of a show TMDB keeps as one long season, so Jellyfin shows the file's name."""
    repaired = set(await session.scalars(text("SELECT DISTINCT args->>'series_id' FROM procrastinate_jobs "
                                              "WHERE task_name = 'fix_jellyfin_show' AND status = 'succeeded'")))
    found = await broken(session, library_id)
    left = [e for e in found if no_numbers(e) or e["SeriesId"] not in repaired]
    return left, [e for e in found if e not in left]


async def _library(session: AsyncSession) -> str:
    if not get_settings().jellyfin_configured:
        raise NotConfigured()
    library_id = (await settings_row.load(session)).jellyfin_library_id
    if not library_id:
        raise NoLibrary()
    return library_id


async def _last_run(session: AsyncSession) -> dict | None:
    from app import queue

    rows = (await session.execute(text(
        "SELECT j.id, j.status, j.args, j.attempts, (SELECT max(at) FROM procrastinate_events WHERE job_id = j.id) AS changed "
        "FROM procrastinate_jobs j WHERE j.task_name = 'fix_jellyfin_show' AND j.args->>'run' = "
        "(SELECT args->>'run' FROM procrastinate_jobs WHERE task_name = 'fix_jellyfin_show' ORDER BY id DESC LIMIT 1) ORDER BY j.id"))).all()
    if not rows:
        return None
    left = sorted((r for r in rows if r.status in ("todo", "doing", "aborting")), key=lambda r: r.status == "todo")
    failed = [r.args["name"] for r in rows if r.status in ("failed", "cancelled", "aborted")]
    return {"state": "running" if left else "failed" if failed else "done", "shows": len(rows),
            "episodes": sum(r.args["episodes"] for r in rows),
            "doneEpisodes": sum(r.args["episodes"] for r in rows if r.status == "succeeded"),
            "current": left[0].args["name"] if left else None, "failedShows": failed,
            "finishedAt": None if left else max(r.changed for r in rows).isoformat(),
            "error": queue.job_errors.get(left[0].id) if left and left[0].status == "todo" and left[0].attempts else None}


async def status(session: AsyncSession) -> dict:
    """The last run, and, when none runs, how many episodes are broken now."""
    run = await _last_run(session)
    out = {"id": "jellyfin", "state": "idle", "shows": 0, "episodes": 0, "doneEpisodes": 0, "current": None, "failedShows": [],
           "finishedAt": None, "error": None, "brokenEpisodes": None, "brokenShows": None, "untitledEpisodes": 0, **(run or {})}
    if out["state"] != "running":
        try:
            left, untitled = await _left(session, await _library(session))
            out |= {"brokenEpisodes": len(left), "brokenShows": len({e["SeriesId"] for e in left}), "untitledEpisodes": len(untitled)}
        except jellyfin.JellyfinError as e:
            out["error"] = {"code": e.code, "detail": {"status": e.status}}
    return out


async def start(session: AsyncSession) -> dict:
    """One job per show with a broken episode; with none left, the ones without a title are looked up again. While a run
    is on, this starts nothing."""
    from app import queue

    async with _starting:
        run = await _last_run(session)
        if run is None or run["state"] != "running":
            shows: dict[str, list[dict]] = {}
            left, untitled = await _left(session, await _library(session))
            for e in left or untitled:
                shows.setdefault(e["SeriesId"], []).append(e)
            started = datetime.now(timezone.utc).isoformat()
            for series_id, episodes in shows.items():
                await queue.defer("fix_jellyfin_show", lock=f"fix-jellyfin-{series_id}", serial="fix-jellyfin", series_id=series_id,
                                  name=episodes[0].get("SeriesName") or "?", episodes=len(episodes), run=started)
            log.info("one-time fix: %d episodes of %d shows to repair in Jellyfin", sum(map(len, shows.values())), len(shows))
    return await status(session)
