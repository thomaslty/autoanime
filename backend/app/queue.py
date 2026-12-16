"""One durable queue per stage, on Procrastinate (jobs live in Postgres, survive restarts, retry with backoff).

  fetch    fetch_feed(link_id)          a season's RSS link → releases
  match    match_season(season_id)      releases → the chosen release per episode
  download download_episode(episode_id) the chosen release → a torrent in the engine
  media    check_media(episode_id)      a finished file → probe, which subtitles, what the convert does
  convert  convert_episode(episode_id)  burn-in + H.264, one at a time (weekly first), then the checks
  import   import_episode(torrent_id)   a finished torrent → the file in /media, named the Sonarr way
  collection read_collection(collection_id)  a Backfill link → its files, tracks and a plan (collections.read)
  import   reload_jellyfin()            the picked Jellyfin library reloads at once; a burst waits for one more
"""
import asyncio
import functools
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import procrastinate
from procrastinate import RetryStrategy
from procrastinate.retry import BaseRetryStrategy, RetryDecision
from sqlalchemy import or_, select, text

from app.api.shapes import publish_episode
from app.config import get_settings
from app.db import SessionLocal
from app.events import hub
from app.models import (
    Anime,
    AnimeEpisode,
    AnimeEpisodeEvent,
    AnimeEpisodeMedia,
    AnimeSeason,
    AnimeSeasonLink,
    AnimeSeasonRelease,
    AnimeTvdbSeason,
    Collection,
    Torrent,
)
from app.services import (
    bangumi_data, catalog, checks, collections, convert, dmhy, folders, jellyfin, library, matcher, media, pipeline, settings_row, storage, subgroups, tmdb,
    tvdb, zhconvert,
)
from app.services.engine import engine

log = logging.getLogger(__name__)
QUEUES = ["fetch", "match", "download", "collection", "media", "convert", "import"]
RETRY = RetryStrategy(max_attempts=5, exponential_wait=6)
# 繁化姬 down: try again in about 1, 1.3, 2, 5 and 18 minutes, then the episode fails and waits for Retry.
CONVERT_RETRY = RetryStrategy(max_attempts=5, wait=60, exponential_wait=4, retry_exceptions={zhconvert.ZhconvertError})
job_errors: dict[int, dict] = {}  # last error per job id, shown on the queue page


class ShareRetry(BaseRetryStrategy):
    """A lost /media or /downloads: again every minute, with no end, and tick_storage pulls it to now once the share is
    back. Any other error: like `then`, 5 tries."""
    max_attempts = None
    WAIT = {"seconds": 60}

    def __init__(self, then: RetryStrategy):
        self.then = then

    def get_retry_decision(self, *, exception, job) -> RetryDecision | None:
        if isinstance(exception, storage.StorageUnreachable):
            return RetryDecision(retry_in=self.WAIT)
        if job.attempts + 1 >= self.then.max_attempts:  # a RetryStrategy alone runs a 6th time; the episode was marked Failed on the 5th
            return None
        return self.then.get_retry_decision(exception=exception, job=job)


SHARE_RETRY = ShareRetry(RETRY)

proc_app = procrastinate.App(connector=procrastinate.PsycopgConnector(conninfo=get_settings().database_url),
                             import_paths=["app.queue"])


def now() -> datetime:
    return datetime.now(timezone.utc)


async def defer(task_name: str, lock: str | None = None, schedule_in: dict | None = None, serial: str | None = None,
                priority: int | None = None, **kwargs) -> int | None:
    """Queue a job unless the same target already waits in the queue; `schedule_in` holds it, like {"seconds": 30}.
    Jobs sharing `serial` run one at a time; a higher `priority` runs first."""
    task = proc_app.tasks[task_name]
    try:
        return await task.configure(queueing_lock=lock, schedule_in=schedule_in, lock=serial,
                                    priority=priority).defer_async(**kwargs)
    except procrastinate.exceptions.AlreadyEnqueued:
        return None


def announced(fn):
    """Tell the queue page when a job starts and when it ends (after Procrastinate has written its status)."""
    @functools.wraps(fn)
    async def run(context, **kwargs):
        job = {"id": context.job.id, "queue": context.job.queue}
        hub.publish("job.updated", {**job, "status": "doing"})
        try:
            return await fn(context, **kwargs)
        finally:
            asyncio.get_running_loop().call_later(0.5, hub.publish, "job.updated", job)
    return run


def _remember_error(context, code: str, **detail) -> None:
    if context and context.job:
        job_errors[context.job.id] = {"code": code, "detail": detail}


@proc_app.task(name="fetch_feed", queue="fetch", retry=RETRY, pass_context=True)
@announced
async def fetch_feed(context, link_id: int) -> int:
    async with SessionLocal() as session:
        link = await session.get(AnimeSeasonLink, link_id)
        if link is None:
            return 0
        try:
            items = await dmhy.fetch(link.url)
        except dmhy.FeedError as e:
            link.error_reason_code, link.error_http_status_number = e.code, e.http_status
            link.last_fetched_time = now()
            await session.commit()
            hub.publish("season.updated", {"seasonId": link.anime_season_id})
            _remember_error(context, e.code, status=e.http_status)
            raise
        matched = await matcher.store_items(session, link, items)
        link.error_reason_code = link.error_http_status_number = None
        link.last_fetched_time = now()
        season = await session.get(AnimeSeason, link.anime_season_id)
        season.last_checked_time = now()
        await session.commit()
        season_id = season.id
    await defer("match_season", lock=f"match-{season_id}", season_id=season_id)
    hub.publish("season.updated", {"seasonId": season_id})
    return matched


@proc_app.task(name="match_season", queue="match", retry=RETRY, pass_context=True)
@announced
async def match_season(context, season_id: int) -> int:
    async with SessionLocal() as session:
        season = await session.get(AnimeSeason, season_id)
        if season is None:
            return 0
        queued = await matcher.choose_releases(session, season)
        await session.commit()
    for episode_id in queued:
        await defer("download_episode", lock=f"download-{episode_id}", episode_id=episode_id)
    hub.publish("season.updated", {"seasonId": season_id})
    return len(queued)


@proc_app.task(name="download_episode", queue="download", retry=RETRY, pass_context=True)
@announced
async def download_episode(context, episode_id: int) -> None:
    from app.services import downloads

    async with SessionLocal() as session:
        ep = await session.get(AnimeEpisode, episode_id)
        if ep is None or ep.anime_season_release_id is None:
            return
        if ep.anime_episode_state_code not in ("queued", "available", "failed", "downloading"):
            return
        if not engine.running:
            _remember_error(context, "engine_unavailable")
            raise RuntimeError("engine not running")
        await downloads.start_download(session, ep)
        await publish_episode(session, ep.id)


async def _waits_for(context, share: storage.StorageUnreachable) -> storage.StorageUnreachable:
    _remember_error(context, storage.StorageUnreachable.code, path=share.path)
    if context and context.job:
        # A wait for a lost share is not a try: Procrastinate adds 1 to attempts when it schedules the retry, so taking
        # 1 off here leaves the 5 tries (RETRY, CONVERT_RETRY) for real failures, however long the share is away.
        async with SessionLocal() as session:
            await session.execute(text("UPDATE procrastinate_jobs SET attempts = greatest(attempts - 1, 0) WHERE id = :id"),
                                  {"id": context.job.id})
            await session.commit()
    log.warning("job %s waits for %s: %s", context.job.id if context and context.job else "-", share.path, share.message)
    return share


async def _give_up_if_last(context, session, ep: AnimeEpisode, code: str, message: str) -> None:
    """The 5th failed try of a job that is not waiting for a share: the episode shows Failed with why, never stays Importing."""
    if context and context.job and context.job.attempts + 1 >= RETRY.max_attempts:
        await session.rollback()
        await session.refresh(ep)
        ep.anime_episode_state_code = "failed"
        m = await pipeline.media_of(session, ep.id)
        if m is not None:
            m.error_reason_code, m.error_message = code, message
        await session.commit()
        await publish_episode(session, ep.id)
        log.error("ep %s: gave up after %d tries: %s", ep.id, RETRY.max_attempts, message)


@proc_app.task(name="import_episode", queue="import", retry=SHARE_RETRY, pass_context=True)
@announced
async def import_episode(context, torrent_id: int, episode_id: int | None = None) -> str | None:
    async with SessionLocal() as session:
        t = await session.get(Torrent, torrent_id)
        if t is None:
            return None
        release = await session.get(AnimeSeasonRelease, t.anime_season_release_id)
        ep = await (session.get(AnimeEpisode, episode_id) if episode_id else
                    session.scalar(select(AnimeEpisode).where(AnimeEpisode.anime_season_release_id == release.id)))
        if ep is None or await pipeline.release_id_of(session, ep) != release.id \
                or ep.anime_episode_state_code not in ("importing", "downloading", "failed"):
            return None  # the release was replaced, or the episode is already in the library
        collection_file = await collections.file_of_episode(session, ep.id)
        replaced = ep.file_path if collection_file is not None else None  # Also replace: the older file goes once this one is in
        season = await session.get(AnimeSeason, ep.anime_season_id)
        anime = await session.get(Anime, season.anime_id)
        m = await pipeline.media_of(session, ep.id)
        if m is not None and m.source_path:
            # the converted mp4 once there is one; else the download as it is (plan none, or kept)
            source = Path(m.output_path or m.source_path)
        else:
            picked = library.pick_video(engine.files(t.id))
            if picked is None:
                _remember_error(context, "copy_failed", path=t.save_path)
                await _give_up_if_last(context, session, ep, "copy_failed", "no video file in the torrent")
                raise RuntimeError("no video file in torrent")
            source = Path(t.save_path) / picked[0]
        if reason := await storage.probe_media(session):
            await storage.report("media", reason)
            raise await _waits_for(context, library.LibraryUnreachable(reason))
        dest = library.episode_path(anime.library_folder, season.season_number, [ep.episode_number], [ep.title],
                                    library.quality_of(release.title), source.suffix)
        state = ep.anime_episode_state_code
        log.debug("import ep %s: %s → %s", ep.id, source, dest)
        try:
            if await asyncio.to_thread(dest.exists) and str(dest) != ep.file_path:
                # a file the library already has under this episode's name, like one Sonarr never listed: it stays as it
                # is and becomes the episode's file; a download never replaces a file that is not the episode's own
                log.warning("import ep %s: %s is already in the library, kept as it is", ep.id, dest)
                copied, size = False, (await asyncio.to_thread(dest.stat)).st_size
            else:
                copied, size = True, await asyncio.to_thread(library.copy_in, source, dest)
        except library.LibraryUnreachable as e:
            await storage.report("media", e.message)
            raise await _waits_for(context, e)
        except library.CopyMismatch as e:
            _remember_error(context, "copy_failed", path=str(dest))
            log.error("import ep %s: %s", ep.id, e)
            await _give_up_if_last(context, session, ep, "copy_failed", str(e))
            raise
        except OSError as e:
            if share := await storage.lost(e):
                raise await _waits_for(context, share) from e
            _remember_error(context, "copy_failed", path=str(dest))
            log.error("import ep %s: copy failed: %s", ep.id, e)
            await _give_up_if_last(context, session, ep, "copy_failed", str(e))
            raise RuntimeError(str(e)) from e
        await session.refresh(ep)
        if await pipeline.release_id_of(session, ep) != release.id or ep.anime_episode_state_code != state:
            if copied:
                library.delete_file(str(dest))  # the user switched release or skipped the episode during the copy
            return None
        if replaced and replaced != str(dest):
            library.delete_file(replaced)
        ep.anime_episode_state_code, ep.file_path, ep.file_size_bytes = "in_library", str(dest), size
        if m is not None and m.output_path:
            convert.cleanup(Path(m.output_path).parent)
            m.output_path = None
        learned = await subgroups.learn(session, release.title)
        await session.commit()
        log.info("import ep %s: copied to %s", ep.id, dest)
        await publish_episode(session, ep.id)
        if learned:
            hub.publish("subgroup.learned", {"id": learned.id, "name": learned.name})
        if collection_file is not None:
            await collections.finish_if_done(session, collection_file.collection_id)
            await publish_collection(collection_file.collection_id)
    await reload_jellyfin_soon()
    return str(dest)


# --- media: check, convert ------------------------------------------------------------

async def queue_media(job: str, episode_id: int, torrent_id: int | None = None, priority: int = pipeline.WEEKLY_PRIORITY) -> None:
    """Queue the job an episode's state now asks for. One already waiting (a 繁化姬 retry later on) is moved to now."""
    if job == "check_media":
        lock, queued = f"check-{episode_id}", await defer("check_media", lock=f"check-{episode_id}", episode_id=episode_id)
    elif job == "convert_episode":
        lock = f"convert-{episode_id}"
        queued = await defer("convert_episode", lock=lock, serial="convert", priority=priority, episode_id=episode_id)
    elif job == "import_episode" and torrent_id:
        lock = f"import-ep-{episode_id}"
        queued = await defer("import_episode", lock=lock, torrent_id=torrent_id, episode_id=episode_id)
    else:
        return
    if queued is None:
        async with SessionLocal() as session:
            await session.execute(text("UPDATE procrastinate_jobs SET scheduled_at = now() WHERE queueing_lock = :lock AND status = 'todo'"),
                                  {"lock": lock})
            await session.commit()


async def _pieces_check(context, session, ep: AnimeEpisode, t: Torrent, source: Path) -> str | None:
    """Read the finished file back from /downloads and compare each piece with the torrent. None when it matches or
    cannot be checked; else the episode's new state: downloading (the pieces that differ download again, once) or
    failed (they differ again after that)."""
    index = next((i for i, p, _ in engine.file_list(t.id) if Path(t.save_path) / p == source), None)
    if index is None:
        return None
    try:
        bad = await asyncio.to_thread(engine.bad_pieces, t.id, index)
    except OSError as e:
        if share := await storage.lost(e):
            raise await _waits_for(context, share) from e
        return None  # not readable: the probe after this says why
    if bad is None:
        log.warning("ep %s: %s has no v1 piece hashes, not checked against the torrent", ep.id, source.name)
    if not bad:
        return None
    message = f"{len(bad)} piece(s) of {source.name} differ from the torrent"
    m = await pipeline.media_of(session, ep.id)
    if m is not None and m.error_reason_code == "download_damaged":
        m.error_message = message
        ep.anime_episode_state_code = "failed"
        await session.commit()
        log.error("ep %s: %s again after downloading them again, gave up", ep.id, message)
        return "failed"
    if m is None:
        m = AnimeEpisodeMedia(anime_episode_id=ep.id, source_path=str(source), video_codec="", video_bit_depth=0,
                              media_plan_code="hold")
        session.add(m)
    m.error_reason_code, m.error_message = "download_damaged", message
    ep.anime_episode_state_code = t.torrent_state_code = "downloading"
    await session.commit()
    engine.recheck(t.id)
    log.warning("ep %s: %s, downloading them again", ep.id, message)
    return "downloading"


@proc_app.task(name="check_media", queue="media", retry=SHARE_RETRY, pass_context=True)
@announced
async def check_media(context, episode_id: int) -> str | None:
    async with SessionLocal() as session:
        ep = await session.get(AnimeEpisode, episode_id)
        if ep is None or ep.anime_episode_state_code != "checking":
            return None
        from_collection = await collections.source_for(session, ep)
        if from_collection is not None:
            t, source, title, choose = from_collection
        else:
            t = await pipeline.torrent_of(session, ep)
            source = pipeline.source_of(t) if t else None
            title, choose = (await session.get(AnimeSeasonRelease, t.anime_season_release_id)).title if t else "", None
        if source is None:
            _remember_error(context, "media_unreadable")
            raise RuntimeError("no video file to check")
        if state := await _pieces_check(context, session, ep, t, source):
            await publish_episode(session, episode_id)
            return state
        try:
            state = await pipeline.check(session, ep, source, title, choose)
        except storage.StorageUnreachable as e:
            raise await _waits_for(context, e)
        await publish_episode(session, episode_id)
        torrent_id = t.id
        priority = pipeline.COLLECTION_PRIORITY if from_collection else pipeline.WEEKLY_PRIORITY
    if state == "importing":
        await queue_media("import_episode", episode_id, torrent_id)
    elif state == "waiting_convert":
        await queue_media("convert_episode", episode_id, priority=priority)
    return state


@proc_app.task(name="convert_episode", queue="convert", retry=ShareRetry(CONVERT_RETRY), pass_context=True)
@announced
async def convert_episode(context, episode_id: int) -> str | None:
    async with SessionLocal() as session:
        ep = await session.get(AnimeEpisode, episode_id)
        m = await pipeline.media_of(session, episode_id)
        if ep is None or m is None or ep.anime_episode_state_code not in ("waiting_convert", "converting"):
            return None
        ep.anime_episode_state_code, m.error_reason_code, m.error_message = "converting", None, None
        m.convert_progress, m.convert_step_code = 0, None
        await session.commit()
        await publish_episode(session, episode_id)
        try:
            found = await pipeline.run_convert(session, ep, m, lambda: publish_episode(session, episode_id))
        except zhconvert.ZhconvertError as e:
            last = context.job.attempts + 1 >= CONVERT_RETRY.max_attempts
            await session.refresh(ep)
            m.error_reason_code, m.error_message = e.code, e.message
            m.convert_step_code = None
            ep.anime_episode_state_code = "failed" if last else "waiting_convert"
            await session.commit()
            await publish_episode(session, episode_id)
            _remember_error(context, e.code, status=e.status)
            (log.error if last else log.warning)("ep %s: 繁化姬 unreachable (%s)%s", episode_id, e.status or e.message,
                                                 ", gave up" if last else ", trying again")
            raise
        except Exception as e:
            if share := await storage.unreachable("downloads"):  # the file is fine, the share is away: wait for it
                await session.rollback()
                await session.refresh(ep)
                m = await pipeline.media_of(session, episode_id)
                m.convert_step_code = None
                ep.anime_episode_state_code = "waiting_convert"
                await session.commit()
                await publish_episode(session, episode_id)
                raise await _waits_for(context, share) from e
            if isinstance(e, (convert.ConvertError, media.MediaError)):  # MediaError: the download is gone or unreadable
                await session.refresh(ep)
                m.error_reason_code, m.error_message, m.convert_step_code = e.code, e.message, None
                ep.anime_episode_state_code = "failed"
                await session.commit()
                await publish_episode(session, episode_id)
                _remember_error(context, e.code, message=e.message)
                log.error("ep %s: convert failed: %s", episode_id, e.message)
                return "failed"
            # never left on converting, where Retry and Keep are refused
            await session.rollback()
            await session.refresh(ep)
            m = await pipeline.media_of(session, episode_id)
            m.error_reason_code, m.convert_step_code = "convert_failed", None
            ep.anime_episode_state_code = "failed"
            await session.commit()
            await publish_episode(session, episode_id)
            log.exception("ep %s: convert failed", episode_id)
            raise
        if found is None:
            return None
        await session.refresh(ep)
        if ep.anime_episode_state_code != "converting":
            return None
        m.convert_step_code = None
        ep.anime_episode_state_code = "importing" if checks.all_passed(found) else "needs_review"
        await session.commit()
        await publish_episode(session, episode_id)
        t = await pipeline.torrent_of(session, ep)
        state, torrent_id = ep.anime_episode_state_code, t.id if t else None
    if state == "importing":
        await queue_media("import_episode", episode_id, torrent_id)
    return state


# --- collections ----------------------------------------------------------------------

async def publish_collection(collection_id: int) -> None:
    """`collection.updated` with the plan page's shape (the API builds it)."""
    try:
        from app.api.collections import publish
    except ImportError:  # the API module comes with the screens
        return
    await publish(collection_id)


# reads run one at a time: one waiting for peers can hold its slot for READ_FOR, and the weekly jobs keep the rest
READ_SERIAL = "read_collection"


@proc_app.task(name="read_collection", queue="collection", retry=RETRY, pass_context=True)
@announced
async def read_collection(context, collection_id: int) -> str | None:
    from app.models import Collection
    async with SessionLocal() as session:
        c = await session.get(Collection, collection_id)
        if c is None or c.collection_state_code != "reading":
            return None
        if not engine.running:
            _remember_error(context, "engine_unavailable")
            raise RuntimeError("engine not running")
        outcome = await collections.read(session, c, publish_collection)
    if outcome == "waiting":
        await defer("read_collection", lock=f"read-{collection_id}", schedule_in={"seconds": 60}, serial=READ_SERIAL,
                    collection_id=collection_id)
    await publish_collection(collection_id)
    return outcome


async def collection_file_finished(torrent_id: int, file_index: int) -> None:
    async with SessionLocal() as session:
        episode_id = await collections.file_finished(session, torrent_id, file_index)
        if episode_id is None:
            return
        await publish_episode(session, episode_id)
    await queue_media("check_media", episode_id)


# --- Jellyfin -------------------------------------------------------------------------
# Single-flight with a dirty flag: the first import reloads the library at once; imports after it join the one job
# waiting under the lock, which goes once Jellyfin says the library is idle and the gap has passed. A burst of 100
# imports in a minute is 2 reloads, and a scan Jellyfin is still running never gets a second one queued behind it.

JELLYFIN_RETRY = RetryStrategy(max_attempts=5, exponential_wait=6, retry_exceptions={jellyfin.JellyfinUnreachable})
JELLYFIN_BUSY_WAIT = 10  # seconds between looks while the library scans
last_jellyfin_reload: float | None = None  # time.monotonic() of the last reload sent; a restart forgets it


async def _jellyfin_library() -> str | None:
    if not get_settings().jellyfin_configured:
        return None
    async with SessionLocal() as session:
        return (await settings_row.load(session)).jellyfin_library_id


async def reload_jellyfin_soon() -> None:
    """After an import: reload the picked library now, or join the reload already waiting."""
    if await _jellyfin_library():
        await defer("reload_jellyfin", lock="reload_jellyfin")


@proc_app.task(name="reload_jellyfin", queue="import", retry=JELLYFIN_RETRY, pass_context=True)
@announced
async def reload_jellyfin(context) -> None:
    global last_jellyfin_reload
    library_id = await _jellyfin_library()
    if not library_id:
        return
    since = time.monotonic() - last_jellyfin_reload if last_jellyfin_reload is not None else math.inf
    try:
        wait = get_settings().jellyfin_reload_gap_seconds - since
        if wait <= 0:
            busy = next((f["refreshStatus"] for f in await jellyfin.libraries() if f["id"] == library_id), None)
            wait = JELLYFIN_BUSY_WAIT if busy in ("Active", "Queued") else 0
        if wait > 0:
            await defer("reload_jellyfin", lock="reload_jellyfin", schedule_in={"seconds": math.ceil(wait)})
            return
        await jellyfin.refresh_library(library_id)
    except jellyfin.JellyfinError as e:
        _remember_error(context, e.code, status=e.status)
        # Never the error text: it carries the address. The key is only ever in a header.
        log.warning("Jellyfin reload failed: %s, %s", e.code, e.status or type(e.__cause__).__name__)
        raise
    last_jellyfin_reload = time.monotonic()
    log.info("Jellyfin library reload sent")


# --- periodic ticks -------------------------------------------------------------------

@proc_app.periodic(cron="* * * * *", periodic_id="feeds")
@proc_app.task(name="tick_feeds", queue="fetch", queueing_lock="tick_feeds")
async def tick_feeds(timestamp: int) -> int:
    """Fetch every link of a season that still waits for episodes, once per feed interval."""
    async with SessionLocal() as session:
        s = await settings_row.load(session)
        due = now() - timedelta(minutes=s.feed_interval_minutes)
        waiting = select(AnimeEpisode.anime_season_id).where(AnimeEpisode.anime_episode_state_code.in_(matcher.FILLABLE))
        links = (await session.scalars(select(AnimeSeasonLink).where(
            AnimeSeasonLink.anime_season_id.in_(waiting),
            (AnimeSeasonLink.last_fetched_time.is_(None)) | (AnimeSeasonLink.last_fetched_time < due)))).all()
        ids = [l.id for l in links]
    for link_id in ids:
        await defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
    return len(ids)


@proc_app.periodic(cron="*/10 * * * *", periodic_id="aired")
@proc_app.task(name="tick_aired", queue="match", queueing_lock="tick_aired")
async def tick_aired(timestamp: int) -> int:
    async with SessionLocal() as session:
        queued = await catalog.mark_aired(session)
        await session.commit()
    for episode_id in queued:
        await defer("download_episode", lock=f"download-{episode_id}", episode_id=episode_id)
    return len(queued)


# The download copy stays while these still read it.
KEEP_DOWNLOAD = ("checking", "waiting_convert", "converting", "needs_review", "importing")


@proc_app.periodic(cron="* * * * *", periodic_id="seeding")
@proc_app.task(name="tick_seeding", queue="download", queueing_lock="tick_seeding")
async def tick_seeding(timestamp: int) -> int:
    """Stop seeding at the ratio or after the days in Settings, then delete the /downloads copy (never before import)."""
    from app.services import downloads

    stopped, done = 0, []
    async with SessionLocal() as session:
        s = await settings_row.load(session)
        rows = (await session.scalars(select(Torrent).where(Torrent.torrent_state_code == "seeding"))).all()
        for t in rows:
            release = await session.get(AnimeSeasonRelease, t.anime_season_release_id)
            ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.anime_season_release_id == release.id))
            if ep is not None and ep.anime_episode_state_code in KEEP_DOWNLOAD:
                continue
            if ep is not None and ep.anime_episode_state_code == "failed" and await pipeline.media_of(session, ep.id) is not None:
                continue  # a convert that failed: Retry converts this copy again
            if ep is None and await session.scalar(select(Collection.id).where(
                    Collection.anime_season_release_id == release.id, Collection.collection_state_code != "done")):
                continue  # a collection still reading, downloading or converting its files
            status = engine.status(t.id)
            size = status.size_bytes if status and status.size_bytes else (release.size_bytes or 0)
            uploaded = status.uploaded_bytes if status else t.uploaded_bytes
            ratio_met = size > 0 and uploaded / size >= float(s.seeding_ratio)
            days_met = t.seed_start_time is not None and now() - t.seed_start_time >= timedelta(days=s.seeding_days)
            if ratio_met or days_met:
                engine.remove(t.id, delete_files=True)
                t.torrent_state_code, t.copy_deleted, t.uploaded_bytes = "finished", True, uploaded
                stopped += 1
                done.append(t)
        await session.commit()
        for t in done:
            await downloads.publish_torrent(session, t)
    return stopped


@proc_app.periodic(cron="* * * * *", periodic_id="stalled")
@proc_app.task(name="tick_stalled", queue="match", queueing_lock="tick_stalled")
async def tick_stalled(timestamp: int) -> int:
    """Jobs left running by a process that died come back within a minute, even after a quick restart."""
    return await retry_stalled_jobs()


@proc_app.periodic(cron="7 * * * *", periodic_id="metadata")
@proc_app.task(name="tick_metadata", queue="fetch", queueing_lock="tick_metadata")
async def tick_metadata(timestamp: int) -> int:
    """Every hour: shows not ended and fetched over 12 h ago get their titles, dates and names again (Sonarr's interval);
    an ended show with no season list saved yet gets it once."""
    return await refresh_due_shows()


REFETCH_AFTER = timedelta(hours=12)


async def refresh_due_shows(limit: int = 20) -> int:
    """At most 20 shows a run, oldest first, so the server's 242 shows spread over the hours. A site that fails leaves
    the show due, for the next run."""
    async with SessionLocal() as session:
        has_seasons = select(AnimeTvdbSeason.id).where(AnimeTvdbSeason.anime_id == Anime.id).exists()
        ids = (await session.scalars(select(Anime.id).where(
            or_(Anime.anime_status_code != "ended", ~has_seasons),
            or_(Anime.last_fetched_time.is_(None), Anime.last_fetched_time < now() - REFETCH_AFTER),
        ).order_by(Anime.last_fetched_time.asc().nulls_first(), Anime.id).limit(limit))).all()
        done = 0
        for anime_id in ids:
            anime = await session.get(Anime, anime_id)
            try:
                show = await tmdb.details(anime.tmdb_id)
                tvdb_id = anime.tvdb_id or show.tvdb_id
                series = await tvdb.series(tvdb_id) if tvdb_id else None
            except (tmdb.TmdbError, tvdb.TvdbError) as e:
                # Never the error text: httpx puts the whole address in it, TMDB's api_key included.
                status = getattr(getattr(e.__cause__, "response", None), "status_code", None)
                log.warning("fetching show %s again failed: %s, %s", anime_id, e.code, status or type(e.__cause__).__name__)
                continue
            await session.refresh(anime)  # you may have renamed it while the sites answered
            await catalog.refresh_anime(session, anime, show, series)
            await session.commit()
            for episode_id in await catalog.rename_tba_files(session, anime_id):
                await publish_episode(session, episode_id)
            done += 1
    return done


@proc_app.periodic(cron="*/15 * * * *", periodic_id="bangumi_data")
@proc_app.task(name="tick_bangumi_data", queue="fetch", queueing_lock="tick_bangumi_data")
async def tick_bangumi_data(timestamp: int) -> int:
    """Once a day: every bangumi-data show with its TMDB id, so a Schedule tile finds the show you have. A site that did
    not answer is asked again 15 minutes later, and what is saved stays."""
    return await refresh_bangumi_data()


async def refresh_bangumi_data() -> int:
    async with SessionLocal() as session:
        last = await bangumi_data.saved_all_time(session)
        if last and now() - last < timedelta(hours=24):
            return 0
        try:
            return await bangumi_data.save_all(session)
        except bangumi_data.BangumiDataError:
            return 0  # fetch() logged why


@proc_app.periodic(cron="*/15 * * * *", periodic_id="library")
@proc_app.task(name="tick_library", queue="import", queueing_lock="tick_library")
async def tick_library(timestamp: int) -> int:
    """/media and the database, both ways: a file you added is In library, one you renamed is followed, one you deleted
    marks its episode 已移除, and a folder no show has is counted for Unmatched folders. With /media away, nothing changes."""
    return await reconcile_library()


async def reconcile_library() -> int:
    """Every show folder is listed once, in a thread, so a slow share never holds the app (14 to 26 s for 249 folders over
    SMB). A share error stops the scan; until the listing is done nothing is changed. Returns how many turned 已移除."""
    removed = 0
    async with SessionLocal() as session:
        try:
            await storage.need_media(session)
            listed = await asyncio.to_thread(lambda: {f: library.show_files(f) for f in library.show_folders()})
            for anime_id in (await session.scalars(select(Anime.id).order_by(Anime.id))).all():
                changed, gone = await _reconcile_show(session, await session.get(Anime, anime_id), listed)
                await session.commit()
                removed += gone
                for season_id in changed:
                    hub.publish("season.updated", {"seasonId": season_id})
            await folders.unmatched(session, listed)
        except storage.StorageUnreachable:
            return removed
        except OSError as e:
            await session.rollback()
            if storage.is_share_error(e):
                await storage.report("media", storage.describe(e))
            log.warning("library scan stopped, the rest stays as it is: %s on %s", storage.describe(e), e.filename)
    return removed


async def _reconcile_show(session, anime: Anime, listed: dict[Path, list[library.FoundFile]]) -> tuple[set[int], int]:
    """One show: the seasons that changed, and how many of its episodes turned 已移除."""
    found = [f for folder in await catalog.folders_for(session, anime, list(listed)) for f in listed[folder]]
    there = {str(f.path) for f in found}
    known = (await session.scalars(select(AnimeEpisode).join(AnimeSeason).where(
        AnimeSeason.anime_id == anime.id, AnimeEpisode.anime_episode_state_code == "in_library", AnimeEpisode.file_path.is_not(None))
        .execution_options(populate_existing=True))).all()
    missing = [ep for ep in known if ep.file_path not in there]
    # asked once more, one by one: imported while the folders were listed, or kept in a folder of its own
    sizes = await asyncio.to_thread(lambda paths: [library.size_of(p) for p in paths], [Path(ep.file_path) for ep in missing])
    gone = [ep for ep, size in zip(missing, sizes) if size is None]
    if not gone and there <= {ep.file_path for ep in known}:
        return set(), 0
    for ep in gone:
        ep.anime_episode_state_code = "removed"  # with its old path and size, so take_files knows the same file under a new name
    await session.flush()
    taken = set(await catalog.take_files(session, anime, found))
    lost = [ep for ep in gone if ep.id not in taken]
    for ep in lost:
        session.add(AnimeEpisodeEvent(anime_episode_id=ep.id, anime_episode_event_type_code="file_deleted", description=ep.file_path))
        ep.file_path, ep.file_size_bytes = None, None
    seasons = set((await session.scalars(select(AnimeEpisode.anime_season_id).where(AnimeEpisode.id.in_(taken)))).all())
    return seasons | {ep.anime_season_id for ep in lost}, len(lost)


@proc_app.periodic(cron="* * * * *", periodic_id="storage")
@proc_app.task(name="tick_storage", queue="match", queueing_lock="tick_storage")
async def tick_storage(timestamp: int) -> int:
    """Every minute: is /media or /downloads lost, or back (storage_outage)."""
    return len(await check_storage())


# The jobs that wait for each share while it is lost (SHARE_RETRY), and the shares each job waits for.
WAITING_ON = {"media": ["import_episode"], "downloads": ["check_media", "convert_episode", "import_episode"]}
WAITING_FOR = {task: [code for code, tasks in WAITING_ON.items() if task in tasks] for tasks in WAITING_ON.values() for task in tasks}


async def check_storage() -> list[str]:
    """Probe both shares; the torrents and jobs waiting for one that answers again go on now, not at their next try."""
    from app.services import downloads

    back = await storage.check_all()
    if "downloads" in back:
        async with SessionLocal() as session:
            await downloads.resume_waiting(session)
    tasks = sorted({task for code in back for task in WAITING_ON[code]})
    if tasks:
        async with SessionLocal() as session:
            await session.execute(text("UPDATE procrastinate_jobs SET scheduled_at = now() "
                                       "WHERE status = 'todo' AND task_name = ANY(:tasks) AND scheduled_at > now()"),
                                  {"tasks": tasks})
            await session.commit()
    return back


async def retry_stalled_jobs() -> int:
    """Jobs left 'doing' by a process that died are put back in the queue once."""
    stalled = list(await proc_app.job_manager.get_stalled_jobs(seconds_since_heartbeat=30))
    for job in stalled:
        await proc_app.job_manager.retry_job_by_id_async(job.id, retry_at=now())
    return len(stalled)
