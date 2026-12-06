"""The two NAS shares: /media (the library) and /downloads. One place says whether a share answers, and keeps each time
one stops answering in `storage_outage`, so the jobs and torrents waiting on it go on once it is back.

A share error is an error number the CIFS client gives for a lost server (EIO, EHOSTDOWN, ...), a share that gives no
answer in PROBE_SECONDS, or an empty /media while the database lists files (an unmounted share). FileNotFoundError is
never one: that file is gone.
"""
import asyncio
import errno
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select

from app.config import get_settings
from app.db import SessionLocal
from app.models import AnimeEpisode, Storage, StorageOutage

log = logging.getLogger(__name__)
PROBE_SECONDS = 10.0
SHARE_ERRNOS = frozenset({errno.EIO, errno.EAGAIN, errno.ESTALE, errno.ENOTCONN, errno.ECONNRESET, errno.ECONNABORTED,
                          errno.ETIMEDOUT, errno.EHOSTDOWN, errno.EHOSTUNREACH, errno.ENETUNREACH})
CODES = ("media", "downloads")


def path_of(storage_code: str) -> Path:
    s = get_settings()
    return s.library_dir if storage_code == "media" else s.downloads_dir


class StorageUnreachable(Exception):
    """A share did not answer; the job waits and tries again (queue.SHARE_RETRY)."""
    code = "storage_unreachable"

    def __init__(self, storage_code: str, message: str = "not reachable"):
        super().__init__(f"{path_of(storage_code)}: {message}")
        self.storage_code, self.message = storage_code, message

    @property
    def path(self) -> str:
        return str(path_of(self.storage_code))


def is_share_error(e: BaseException) -> bool:
    return isinstance(e, OSError) and e.errno in SHARE_ERRNOS


def describe(e: BaseException) -> str:
    """`Host is down (errno 112)`, the way `storage_outage.error_message` keeps it."""
    if isinstance(e, OSError) and e.errno:
        return f"{e.strerror or os.strerror(e.errno)} (errno {e.errno})"
    return f"{type(e).__name__}: {e}"


def _check(storage_code: str, expect_files: bool) -> str | None:
    """Blocking: the share's root is a folder that lists and reports its free space. None when it answers."""
    root = path_of(storage_code)
    try:
        if not root.is_dir():
            return f"{root} is not there"
        with os.scandir(root) as entries:
            has_entries = any(True for _ in entries)
        os.statvfs(root)
    except OSError as e:
        return describe(e)
    if expect_files and not has_entries:
        return "empty while the database lists files"
    return None


async def probe(storage_code: str, expect_files: bool = False) -> str | None:
    """None when the share answers, else why not. The check runs in a thread, so a share that hangs holds that thread
    only, never the event loop that serves the API and the worker."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(_check, storage_code, expect_files), PROBE_SECONDS)
    except TimeoutError:
        return f"no answer in {PROBE_SECONDS:g} s"


async def library_lists_files(session) -> bool:
    return bool(await session.scalar(select(func.count()).select_from(AnimeEpisode).where(
        AnimeEpisode.anime_episode_state_code == "in_library", AnimeEpisode.file_path.is_not(None))))


async def probe_media(session) -> str | None:
    return await probe("media", expect_files=await library_lists_files(session))


async def lost(e: BaseException) -> StorageUnreachable | None:
    """The share an error came from, when the share is lost: one that does not answer now, or a share error number.
    It is saved as an outage. None for any other error, like a file that is not there."""
    if not isinstance(e, OSError):
        return None
    async with SessionLocal() as session:
        has_files = await library_lists_files(session)
    for code in CODES:
        reason = await probe(code, expect_files=has_files and code == "media")
        if reason:
            break
    else:
        if not is_share_error(e):
            return None
        downloads = str(path_of("downloads"))
        code = "downloads" if e.filename and str(e.filename).startswith(downloads) else "media"
        reason = describe(e)
    await report(code, reason)
    return StorageUnreachable(code, reason)


async def _open_outage(session, storage_code: str) -> StorageOutage | None:
    # The lock on the share's own storage row makes two jobs that find it away at once write one row.
    await session.execute(select(Storage.code).where(Storage.code == storage_code).with_for_update())
    return await session.scalar(select(StorageOutage).where(StorageOutage.storage_code == storage_code,
                                                            StorageOutage.restored.is_(False)))


async def report(storage_code: str, message: str) -> None:
    """Keep that the share stopped answering: one open row per share. Its own session, so the caller's unfinished
    changes are never committed with it."""
    async with SessionLocal() as session:
        if await _open_outage(session, storage_code) is None:
            session.add(StorageOutage(storage_code=storage_code, error_message=message[:2000]))
            log.warning("%s stopped answering: %s", path_of(storage_code), message)
        await session.commit()


async def check_all() -> list[str]:
    """Every minute (queue.tick_storage): probe both shares, open a row for one that went away, restore the open row of
    one that answers again. Returns the shares that came back."""
    async with SessionLocal() as session:
        has_files = await library_lists_files(session)
    back = []
    for code in CODES:
        reason = await probe(code, expect_files=has_files and code == "media")
        async with SessionLocal() as session:
            outage = await _open_outage(session, code)
            if reason and outage is None:
                session.add(StorageOutage(storage_code=code, error_message=reason[:2000]))
                log.warning("%s stopped answering: %s", path_of(code), reason)
            elif reason is None and outage is not None:
                outage.restored = True
                away = datetime.now(timezone.utc) - outage.created_time
                log.info("%s answers again after %d min %d s", path_of(code), away.seconds // 60, away.seconds % 60)
                back.append(code)
            await session.commit()
    return back
