"""Health, the first-start migration's progress, and live events."""
import asyncio
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.shapes import ApiError, library_offline, migration_json
from app.config import get_settings
from app.db import get_session
from app.events import hub
from app.models import Collection, Torrent
from app.services import storage
from app.services.engine import engine

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)


@router.get("/system/status")
async def get_system_status(session: AsyncSession = Depends(get_session)):
    env = get_settings()
    # each look at a share runs in a thread with a 10 s limit: a NAS that hangs never holds the app
    offline, media_usage, dl_usage = await asyncio.gather(library_offline(session), storage.usage("media"), storage.usage("downloads"))
    lib = {"path": str(env.library_dir), "state": "unreachable" if offline else "ok", **({} if offline else media_usage or {})}
    # a collection still being read, or read and not started, is hidden on Downloads: it is not counted here either
    active = await session.scalar(
        select(func.count()).select_from(Torrent)
        .outerjoin(Collection, Collection.anime_season_release_id == Torrent.anime_season_release_id)
        .where(Torrent.torrent_state_code.in_(("metadata", "downloading")),
               or_(Collection.id.is_(None), Collection.collection_state_code.not_in(("reading", "analysing", "ready")))))
    failed = await session.scalar(text("SELECT count(*) FROM procrastinate_jobs WHERE status = 'failed' OR (status = 'todo' AND attempts > 0)"))
    return {"database": "ok",
            "engine": {"state": "ok" if engine.running else "down", "version": engine.version, "listenPort": engine.listen_port},
            "library": lib, "downloads": {"path": str(env.downloads_dir), "state": "ok" if dl_usage else "unreachable", **(dl_usage or {})},
            "tmdb": "ok" if env.tmdb_api_key else "missing_key", "bangumi": "ok",
            "migration": await migration_json(session), "activeDownloads": active, "failedJobs": failed}


@router.post("/system/migration/retry")
async def retry_migration(session: AsyncSession = Depends(get_session)):
    from app.services import migration
    await migration.retry_now()
    log.info("first start: retry now")
    return await migration_json(session)


@router.delete("/system/legacy-tables")
async def drop_legacy_tables(session: AsyncSession = Depends(get_session)):
    from app.services import migration
    m = await migration_json(session)
    if m["state"] != "done":
        raise ApiError("migration_not_done", 409)
    await migration.drop_legacy_tables()
    log.info("first start: the old tables dropped")
    return await migration_json(session)


@router.get("/events")
async def events():
    return StreamingResponse(hub.stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/health")
async def health():
    return {"ok": True}
