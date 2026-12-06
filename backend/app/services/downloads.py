"""Between the engine and the database: torrent rows, episode states and the import hand-off."""
import asyncio
import concurrent.futures
import logging
import os
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import SessionLocal
from app.events import hub
from app.models import AnimeEpisode, AnimeSeason, AnimeSeasonRelease, Collection, Torrent
from app.services import settings_row, storage
from app.services.engine import AddRequest, TorrentStatus, engine
from app.api.shapes import publish_episode

log = logging.getLogger(__name__)
ACTIVE = ("metadata", "queued", "downloading", "paused", "seeding", "error")
_last_write: dict[int, tuple[float, str]] = {}
_where: dict[int, dict] = {}  # torrent id → {animeId, seasonId, episodeId}, so live events say which screen they belong to
_loop: asyncio.AbstractEventLoop | None = None
_saving: set[concurrent.futures.Future] = set()  # resume data on its way to the database
_collection_sent: dict[int, float] = {}  # collection id → when its page last got the download progress


def now() -> datetime:
    return datetime.now(timezone.utc)


async def episode_of_torrent(session: AsyncSession, torrent: Torrent) -> AnimeEpisode | None:
    return await session.scalar(select(AnimeEpisode).where(AnimeEpisode.anime_season_release_id == torrent.anime_season_release_id))


async def where(session: AsyncSession, t: Torrent) -> dict:
    """The anime, season and episode a torrent belongs to, remembered for the engine's status events."""
    release = await session.get(AnimeSeasonRelease, t.anime_season_release_id)
    season = await session.get(AnimeSeason, release.anime_season_id) if release else None
    ep = await episode_of_torrent(session, t)
    collection_id = await session.scalar(select(Collection.id).where(Collection.anime_season_release_id == t.anime_season_release_id))
    _where[t.id] = {"animeId": season.anime_id if season else None, "seasonId": season.id if season else None,
                    "episodeId": ep.id if ep else None, "collectionId": collection_id}
    return _where[t.id]


async def publish_torrent(session: AsyncSession, t: Torrent) -> None:
    from app.api.downloads import torrent_rows
    rows = await torrent_rows(session, [t.id])
    if rows:
        hub.publish("torrent.updated", rows[0])


def add_request(t: Torrent, release: AnimeSeasonRelease, reading: bool = False) -> AddRequest:
    """`reading`: a collection still being read fetches only the parts it reads (the start and the middle of each episode)."""
    from app.services.collections import read_plan
    return AddRequest(torrent_id=t.id, save_path=t.save_path, magnet=release.magnet_uri, torrent_file=release.torrent_file,
                      fastresume=t.fastresume, paused=t.torrent_state_code == "paused", parts_of=read_plan if reading else None)


async def start_download(session: AsyncSession, episode: AnimeEpisode) -> Torrent:
    """One torrent for the episode's chosen release; a second call while it exists changes nothing."""
    release = await session.get(AnimeSeasonRelease, episode.anime_season_release_id)
    t = await session.scalar(select(Torrent).where(Torrent.anime_season_release_id == release.id))
    if t is not None and t.torrent_state_code == "seeding":  # the download copy is still here: check and import it again
        from app import queue
        episode.anime_episode_state_code = "checking"
        await session.commit()
        await queue.queue_media("check_media", episode.id)
        return t
    if t is not None and t.torrent_state_code == "finished":  # seeding ended and the copy is gone: start over
        if engine.has(t.id):
            engine.remove(t.id, delete_files=False)
        _where.pop(t.id, None)
        await session.delete(t)
        await session.flush()
        t = None
    if t is None:
        t = Torrent(anime_season_release_id=release.id, torrent_state_code="metadata", save_path=str(get_settings().downloads_dir))
        session.add(t)
        await session.flush()
    elif t.torrent_state_code == "error":
        t.torrent_state_code, t.error_reason_code, t.error_message = "metadata", None, None
        if engine.has(t.id):
            engine.remove(t.id, delete_files=False)
    episode.anime_episode_state_code = "downloading"
    await session.commit()
    if engine.running and not engine.has(t.id):
        try:
            engine.add(add_request(t, release))
        except RuntimeError as e:  # libtorrent: duplicate torrent
            log.warning("add torrent %s: %s", t.id, e)
    await where(session, t)
    await publish_torrent(session, t)
    return t


async def stop_torrent(session: AsyncSession, t: Torrent, delete_files: bool) -> None:
    engine.remove(t.id, delete_files=delete_files)
    _where.pop(t.id, None)
    await session.delete(t)
    hub.publish("torrent.removed", {"id": t.id})


# --- engine callbacks (called on the libtorrent thread) ---------------------------

def _run(coro) -> concurrent.futures.Future | None:
    if _loop and not _loop.is_closed():
        return asyncio.run_coroutine_threadsafe(coro, _loop)
    return None


def on_status(statuses: list[TorrentStatus]) -> None:
    for s in statuses:
        hub.publish_threadsafe("torrent.updated", {"id": s.torrent_id, **_where.get(s.torrent_id, {}), "state": s.state,
                                                   "progress": s.progress, "downRate": s.down_rate, "upRate": s.up_rate,
                                                   "peers": s.peers, "seeds": s.seeds, "sizeBytes": s.size_bytes,
                                                   "uploadedBytes": s.uploaded_bytes})
    import time
    for s in statuses:  # a collection's page follows its files while they download, every 2 s at most
        cid = _where.get(s.torrent_id, {}).get("collectionId")
        if cid and s.state == "downloading" and time.time() - _collection_sent.get(cid, 0) >= 2:
            from app import queue
            _collection_sent[cid] = time.time()
            _run(queue.publish_collection(cid))
    due = []
    for s in statuses:
        last = _last_write.get(s.torrent_id)
        if last is None or last[1] != s.state or time.time() - last[0] > 15:
            _last_write[s.torrent_id] = (time.time(), s.state)
            due.append(s)
    if due:
        _run(_save_statuses(due))


async def _save_statuses(statuses: list[TorrentStatus]) -> None:
    async with SessionLocal() as session:
        for s in statuses:
            t = await session.get(Torrent, s.torrent_id)
            if t is None:
                continue
            t.progress = Decimal(str(round(s.progress, 4)))
            t.uploaded_bytes = s.uploaded_bytes
            if s.state in ("metadata", "queued", "downloading", "paused") and t.torrent_state_code not in ("seeding", "finished", "error"):
                t.torrent_state_code = s.state
        await session.commit()


def on_finished(torrent_id: int) -> None:
    _run(_finished(torrent_id))


async def _finished(torrent_id: int) -> None:
    from app import queue

    async with SessionLocal() as session:
        t = await session.get(Torrent, torrent_id)
        if t is None or t.torrent_state_code == "finished":
            return
        c = await session.scalar(select(Collection).where(Collection.anime_season_release_id == t.anime_season_release_id))
        if c is not None:
            # a collection: the parts it read are not a finished download; each picked file reports on its own
            if c.collection_state_code == "downloading":
                c.collection_state_code = "processing"
            if c.collection_state_code in ("reading", "analysing", "ready"):
                await session.commit()
                return
        t.torrent_state_code, t.error_reason_code, t.error_message = "seeding", None, None
        t.progress = Decimal("1")
        t.seed_start_time = t.seed_start_time or now()
        ep = await episode_of_torrent(session, t)
        needs_check = ep is not None and ep.anime_episode_state_code in ("downloading", "failed", "queued", "available")
        if needs_check:
            ep.anime_episode_state_code = "checking"
        await session.commit()
        await publish_torrent(session, t)
        if ep is not None:
            await publish_episode(session, ep.id)
    if needs_check:
        await queue.queue_media("check_media", ep.id)


def on_file_finished(torrent_id: int, file_index: int) -> None:
    from app import queue
    _run(queue.collection_file_finished(torrent_id, file_index))


def on_resume_data(torrent_id: int, data: bytes) -> None:
    future = _run(_save_resume(torrent_id, data))
    if future:
        _saving.add(future)
        future.add_done_callback(_saving.discard)


async def _save_resume(torrent_id: int, data: bytes) -> None:
    async with SessionLocal() as session:
        t = await session.get(Torrent, torrent_id)
        if t is not None:
            t.fastresume = data
            await session.commit()


def on_error(torrent_id: int, message: str, error_number: int = 0) -> None:
    _run(_error(torrent_id, message, error_number))


async def _error(torrent_id: int, message: str, error_number: int = 0) -> None:
    """A lost /downloads (a share error number, or the share itself not answering) only makes the torrent wait: the
    episode stays Downloading and resume_waiting starts it again once the share answers. Other errors fail the episode."""
    lost = f"{os.strerror(error_number)} (errno {error_number})" if error_number in storage.SHARE_ERRNOS \
        else await storage.probe("downloads")
    async with SessionLocal() as session:
        t = await session.get(Torrent, torrent_id)
        if t is None:
            return
        if lost:
            if (t.torrent_state_code, t.error_reason_code) != ("error", "downloads_unreachable"):  # libtorrent repeats the alert
                t.torrent_state_code, t.error_reason_code, t.error_message = "error", "downloads_unreachable", message
                await session.commit()
                log.warning("torrent %s waits for %s: %s", torrent_id, storage.path_of("downloads"), message)
                await publish_torrent(session, t)
            await storage.report("downloads", lost)
            return
        disk = any(w in message.lower() for w in ("write", "space", "permission", "denied", "read-only", "no such file"))
        t.torrent_state_code, t.error_reason_code, t.error_message = "error", "disk_write_failed" if disk else "torrent_error", message
        ep = await episode_of_torrent(session, t)
        if ep is not None and ep.anime_episode_state_code == "downloading":
            ep.anime_episode_state_code = "failed"
        await session.commit()
        await publish_torrent(session, t)
        if ep is not None:
            await publish_episode(session, ep.id)


async def resume_waiting(session: AsyncSession) -> int:
    """/downloads answers again: every torrent waiting for it goes on where it was."""
    waiting = (await session.scalars(select(Torrent).where(Torrent.torrent_state_code == "error",
                                                          Torrent.error_reason_code == "downloads_unreachable"))).all()
    for t in waiting:
        engine.resume_after_error(t.id)
        # one that had finished seeds on, so tick_seeding still ends it at the ratio or the days
        t.torrent_state_code = "seeding" if t.progress >= 1 else "downloading"
        t.error_reason_code = t.error_message = None
    await session.commit()
    for t in waiting:
        await publish_torrent(session, t)
    if waiting:
        log.info("%d torrents go on now that %s answers", len(waiting), storage.path_of("downloads"))
    return len(waiting)


# --- start and stop ---------------------------------------------------------------

async def start(interface: str = "0.0.0.0", dht: bool = True, listen_port: int | None = None) -> None:
    """Start the engine and add back every torrent that has not finished, from its resume data."""
    global _loop
    _loop = asyncio.get_running_loop()
    hub.loop = _loop
    async with SessionLocal() as session:
        s = await settings_row.load(session)
        engine.on_status, engine.on_finished, engine.on_resume_data, engine.on_error = on_status, on_finished, on_resume_data, on_error
        engine.on_file_finished = on_file_finished
        engine.start(listen_port=s.listen_port if listen_port is None else listen_port, interface=interface,
                     max_active_downloads=s.max_active_downloads, download_limit_kbps=s.download_limit_kbps,
                     upload_limit_kbps=s.upload_limit_kbps, dht=dht)
        rows = (await session.execute(select(Torrent, AnimeSeasonRelease).join(AnimeSeasonRelease)
                                      .where(Torrent.torrent_state_code.in_(ACTIVE)))).all()
        reading = set((await session.scalars(select(Collection.anime_season_release_id)
                                             .where(Collection.collection_state_code == "reading"))).all())
        for t, release in rows:
            await where(session, t)
            try:
                engine.add(add_request(t, release, reading=release.id in reading))
            except Exception:
                log.exception("re-adding torrent %s", t.id)


def stop() -> None:
    """Stop the engine and wait until its last resume data is in the database. Runs in a thread, off the event loop."""
    engine.stop()
    concurrent.futures.wait(list(_saving), timeout=10)
