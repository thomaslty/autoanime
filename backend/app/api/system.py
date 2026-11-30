"""Health, the first-start migration's progress, and live events."""
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.shapes import ApiError, iso, library_offline
from app.config import get_settings
from app.db import get_session
from app.events import hub
from app.models import DataMigrationStep, Torrent
from app.services import library
from app.services.engine import engine

router = APIRouter(prefix="/api")


async def migration_json(session: AsyncSession) -> dict:
    steps = {s.data_migration_source_code: s for s in (await session.scalars(select(DataMigrationStep))).all()}
    legacy = bool(await session.scalar(text("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_name LIKE 'legacy\\_%'")))
    env = get_settings()
    out = []
    for source in ("autoanime", "sonarr"):
        s = steps.get(source)
        state = s.data_migration_state_code if s else "waiting"
        out.append({"id": source, "state": state, "done": s.shows_done if s else 0, "total": s.shows_total if s else 0,
                    "links": s.links_imported if s else 0, "episodes": s.episodes_imported if s else 0,
                    "added": s.shows_added if s else 0, "updated": s.shows_updated if s else 0,
                    **({"url": env.migrate_sonarr_url or None} if source == "sonarr" else {}),
                    "error": {"code": s.error_reason_code, "detail": {"url": env.migrate_sonarr_url}} if s and s.error_reason_code else None,
                    "nextRetryAt": iso(s.next_retry_time) if s else None})
    finished = all(x["state"] in ("done", "skipped") for x in out)
    started = min((s.created_time for s in steps.values()), default=None)
    ended = max((s.updated_time for s in steps.values()), default=None) if finished and steps else None
    any_failed = any(x["state"] == "failed" for x in out)
    return {"state": "done" if finished else "failed" if any_failed else "running", "startedAt": iso(started),
            "finishedAt": iso(ended), "legacyTablesKept": legacy, "steps": out}


@router.get("/system/status")
async def get_system_status(session: AsyncSession = Depends(get_session)):
    env = get_settings()
    offline = await library_offline(session)
    lib = {"path": str(env.library_dir), "state": "unreachable" if offline else "ok", **({} if offline else library.disk_usage(env.library_dir) or {})}
    dl_usage = library.disk_usage(env.downloads_dir)
    active = await session.scalar(select(func.count()).select_from(Torrent).where(Torrent.torrent_state_code.in_(("metadata", "downloading"))))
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
    return await migration_json(session)


@router.delete("/system/legacy-tables")
async def drop_legacy_tables(session: AsyncSession = Depends(get_session)):
    from app.services import migration
    m = await migration_json(session)
    if m["state"] != "done":
        raise ApiError("migration_not_done", 409)
    await migration.drop_legacy_tables()
    return await migration_json(session)


@router.get("/events")
async def events():
    return StreamingResponse(hub.stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/health")
async def health():
    return {"ok": True}
