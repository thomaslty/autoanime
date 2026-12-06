"""The downloads page (the built-in engine's torrents) and the job queue page (Procrastinate)."""
import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import queue
from app.api.shapes import ApiError, iso, seeding_ends_at
from app.db import get_session
from app.models import (
    Anime, AnimeEpisode, AnimeSeason, AnimeSeasonLink, AnimeSeasonRelease, Collection, CollectionFile, StorageOutage, Torrent,
)
from app.services import downloads, settings_row, storage
from app.services.engine import engine

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)


async def torrent_rows(session: AsyncSession, ids: list[int] | None = None) -> list[dict]:
    s = await settings_row.load(session)
    stmt = (select(Torrent, AnimeSeasonRelease, AnimeEpisode, AnimeSeason, Anime)
            .join(AnimeSeasonRelease, Torrent.anime_season_release_id == AnimeSeasonRelease.id)
            .outerjoin(AnimeEpisode, AnimeEpisode.anime_season_release_id == AnimeSeasonRelease.id)
            .join(AnimeSeason, AnimeSeason.id == AnimeSeasonRelease.anime_season_id)
            .join(Anime, Anime.id == AnimeSeason.anime_id).order_by(Torrent.created_time.desc()))
    if ids:
        stmt = stmt.where(Torrent.id.in_(ids))
    # a collection's torrent shows once it is started; while it is read only the parts it reads come
    stmt = stmt.add_columns(Collection).outerjoin(Collection, Collection.anime_season_release_id == AnimeSeasonRelease.id)
    rows = [r for r in (await session.execute(stmt)).all()
            if r[5] is None or r[5].collection_state_code not in ("reading", "analysing", "ready")]
    picked = {}
    if any(r[5] for r in rows):
        cids = [r[5].id for r in rows if r[5]]
        for cid, total, chosen in (await session.execute(
                select(CollectionFile.collection_id, func.count(), func.count(CollectionFile.anime_episode_id))
                .where(CollectionFile.collection_id.in_(cids)).group_by(CollectionFile.collection_id))).all():
            picked[cid] = (chosen, total)
    out = []
    for t, rel, ep, season, anime, c in rows:
        st = engine.status(t.id)
        size = (st.size_bytes if st and st.size_bytes else rel.size_bytes) or 0
        state = t.torrent_state_code if t.torrent_state_code in ("finished", "error") else (st.state if st else t.torrent_state_code)
        progress = st.progress if st else float(t.progress)
        uploaded = st.uploaded_bytes if st else t.uploaded_bytes
        down = st.down_rate if st else 0
        out.append({
            "id": t.id, "infoHash": rel.info_hash, "name": rel.title, "animeId": anime.id, "seasonId": season.id,
            "episodeId": ep.id if ep else None, "state": state, "progress": progress, "sizeBytes": size,
            "downRate": down, "upRate": st.up_rate if st else 0, "uploadedBytes": uploaded,
            "peers": st.peers if st else 0, "seeds": st.seeds if st else 0, "addedAt": iso(t.created_time),
            "seedingSince": iso(t.seed_start_time), "finishedAt": iso(t.updated_time) if t.torrent_state_code == "finished" else None,
            "error": {"code": t.error_reason_code, "detail": {"path": t.save_path, "message": t.error_message}} if t.error_reason_code else None,
            "copyDeleted": t.copy_deleted, "animeNameZh": anime.name_zh, "seasonNumber": season.season_number,
            "episodeNumber": ep.episode_number if ep else None, "ratio": uploaded / size if size else 0,
            "etaSeconds": int((1 - progress) * size / down) if state == "downloading" and down else None,
            "seedingEndsAt": seeding_ends_at(t, s.seeding_days) if state == "seeding" else None,
            "collectionId": c.id if c else None, "filesPicked": picked.get(c.id, (0, 0))[0] if c else None,
            "filesTotal": picked.get(c.id, (0, 0))[1] if c else None,
        })
    return out


@router.get("/downloads")
async def list_downloads(session: AsyncSession = Depends(get_session)):
    return await torrent_rows(session)


async def _torrent(session: AsyncSession, torrent_id: int) -> Torrent:
    t = await session.get(Torrent, torrent_id)
    if t is None:
        raise ApiError("not_found", 404)
    return t


@router.post("/downloads/{torrent_id}/pause")
async def pause_download(torrent_id: int, session: AsyncSession = Depends(get_session)):
    t = await _torrent(session, torrent_id)
    engine.pause(t.id)
    t.torrent_state_code = "paused"
    await session.commit()
    log.info("torrent %s: paused", t.id)
    return (await torrent_rows(session, [t.id]))[0]


@router.post("/downloads/{torrent_id}/resume")
async def resume_download(torrent_id: int, session: AsyncSession = Depends(get_session)):
    t = await _torrent(session, torrent_id)
    engine.resume(t.id)
    t.torrent_state_code = "seeding" if t.progress >= 1 else "downloading"
    await session.commit()
    log.info("torrent %s: resumed", t.id)
    return (await torrent_rows(session, [t.id]))[0]


@router.post("/downloads/{torrent_id}/retry")
async def retry_download(torrent_id: int, session: AsyncSession = Depends(get_session)):
    t = await _torrent(session, torrent_id)
    ep = await downloads.episode_of_torrent(session, t)
    if ep is None:
        raise ApiError("not_found", 404)
    t = await downloads.start_download(session, ep)
    log.info("torrent %s: retry for ep %s", t.id, ep.id)
    return (await torrent_rows(session, [t.id]))[0]


@router.delete("/downloads/{torrent_id}")
async def remove_download(torrent_id: int, deleteData: bool = False, session: AsyncSession = Depends(get_session)):
    """The library copy is never touched here. An episode still downloading becomes skipped."""
    t = await _torrent(session, torrent_id)
    ep = await downloads.episode_of_torrent(session, t)
    if ep is not None and ep.anime_episode_state_code in ("downloading", "queued", "failed"):
        ep.anime_episode_state_code = "skipped"
    await downloads.stop_torrent(session, t, delete_files=deleteData)
    await session.commit()
    log.info("torrent %s: removed, %s", t.id, "its /downloads copy deleted" if deleteData else "its /downloads copy kept")
    return {"ok": True}


# --- queues -------------------------------------------------------------------------

QUEUE_WORKERS = {"fetch": 2, "match": 1, "download": 2, "import": 1, "media": 1, "convert": 1, "collection": 1}


@router.get("/queues")
async def get_queues(session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(_sql(
        "SELECT queue_name, status, count(*) AS n, "
        "count(*) FILTER (WHERE status = 'todo' AND attempts > 0) AS retrying "
        "FROM procrastinate_jobs WHERE task_name NOT LIKE 'tick_%' GROUP BY queue_name, status"))).all()
    recent = dict((await session.execute(_sql(
        "SELECT j.queue_name, count(*) FROM procrastinate_jobs j JOIN procrastinate_events e ON e.job_id = j.id "
        "WHERE e.type = 'succeeded' AND e.at > now() - interval '24 hours' GROUP BY j.queue_name"))).all())
    out = []
    for qid, workers in QUEUE_WORKERS.items():
        counts = {status: n for name, status, n, _ in rows if name == qid}
        retrying = sum(r for name, status, _, r in rows if name == qid and status == "todo")
        out.append({"id": qid, "workers": workers, "todo": counts.get("todo", 0) - retrying, "doing": counts.get("doing", 0),
                    "failed": counts.get("failed", 0) + retrying, "succeeded24h": recent.get(qid, 0)})
    return out


def _sql(text: str):
    from sqlalchemy import text as t
    return t(text)


async def _target(session: AsyncSession, task: str, args: dict) -> dict:
    anime = season = None
    extra = {}
    if "link_id" in args:
        link = await session.get(AnimeSeasonLink, args["link_id"])
        season = await session.get(AnimeSeason, link.anime_season_id) if link else None
        extra["linkKeyword"] = link.keyword if link else None
    elif "season_id" in args:
        season = await session.get(AnimeSeason, args["season_id"])
        extra["found"] = await session.scalar(select(func.count()).select_from(AnimeSeasonRelease)
                                              .where(AnimeSeasonRelease.anime_season_id == args["season_id"]))
    elif "collection_id" in args:
        c = await session.get(Collection, args["collection_id"])
        release = await session.get(AnimeSeasonRelease, c.anime_season_release_id) if c else None
        season = await session.get(AnimeSeason, release.anime_season_id) if release else None
        # a removed collection's jobs stay listed: named by its number, so the label has no blank {title}
        extra["collectionId"], extra["title"] = (c.id, release.title) if c else (None, f"#{args['collection_id']}")
    elif "episode_id" in args:
        ep = await session.get(AnimeEpisode, args["episode_id"])
        season = await session.get(AnimeSeason, ep.anime_season_id) if ep else None
        extra["episode"] = ep.episode_number if ep else None
        cid = await session.scalar(select(CollectionFile.collection_id).where(CollectionFile.anime_episode_id == ep.id)) if ep else None
        if cid:
            extra["collectionId"] = cid
    elif "torrent_id" in args:
        t = await session.get(Torrent, args["torrent_id"])
        ep = await downloads.episode_of_torrent(session, t) if t else None
        season = await session.get(AnimeSeason, ep.anime_season_id) if ep else None
        extra["episode"] = ep.episode_number if ep else None
    if season:
        anime = await session.get(Anime, season.anime_id)
    return {"animeId": anime.id if anime else None, "nameZh": anime.name_zh if anime else task,
            "season": season.season_number if season else None, **extra}


@router.get("/jobs")
async def list_jobs(queue_name: str = Query("all", alias="queue"), status: str = "all", session: AsyncSession = Depends(get_session)):
    return await _jobs(session, queue_name, status)


async def _jobs(session: AsyncSession, queue_name: str, status: str, ids: list[int] | None = None) -> list[dict]:
    where, params = ["task_name NOT LIKE 'tick_%'"], {}
    if queue_name != "all":
        where.append("queue_name = :q")
        params["q"] = queue_name
    if ids:
        where.append("id = ANY(:ids)")
        params["ids"] = ids
    rows = (await session.execute(_sql(
        "SELECT j.id, j.queue_name, j.task_name, j.status, j.args, j.attempts, j.scheduled_at, "
        "(SELECT min(at) FROM procrastinate_events WHERE job_id = j.id AND type = 'deferred') AS created, "
        "(SELECT max(at) FROM procrastinate_events WHERE job_id = j.id AND type = 'started') AS started, "
        "(SELECT max(at) FROM procrastinate_events WHERE job_id = j.id AND type IN ('succeeded','failed','cancelled','aborted')) AS finished "
        f"FROM procrastinate_jobs j WHERE {' AND '.join(where)} ORDER BY j.id DESC LIMIT 300"), params)).all()
    lost = set((await session.scalars(select(StorageOutage.storage_code).where(StorageOutage.restored.is_(False)))).all())
    out = []
    for r in rows:
        shown = {"aborted": "cancelled", "aborting": "doing"}.get(r.status, r.status)
        retrying = r.status == "todo" and r.attempts > 0
        if retrying:
            shown = "failed"
        if status != "all" and shown != status:
            continue
        err = queue.job_errors.get(r.id)
        if err is None and r.task_name == "fetch_feed" and (shown == "failed"):
            link = await session.get(AnimeSeasonLink, r.args.get("link_id"))
            if link and link.error_reason_code:
                err = {"code": link.error_reason_code, "detail": {"status": link.error_http_status_number}}
        if err is None and retrying and (share := next((c for c in queue.WAITING_FOR.get(r.task_name, ()) if c in lost), None)):
            err = {"code": "storage_unreachable", "detail": {"path": str(storage.path_of(share))}}  # the reason a restart forgot
        waits = err is not None and err["code"] == "storage_unreachable"
        out.append({"id": r.id, "queue": r.queue_name, "task": r.task_name, "target": await _target(session, r.task_name, r.args),
                    "status": shown, "attempts": r.attempts,
                    "maxAttempts": None if waits else queue.RETRY.max_attempts, "createdAt": iso(r.created), "startedAt": iso(r.started),
                    "finishedAt": iso(r.finished), "nextRetryAt": iso(r.scheduled_at) if retrying else None,
                    "error": err if shown == "failed" else None})
    return out


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: int, session: AsyncSession = Depends(get_session)):
    # A job between automatic tries waits in todo; retrying it now moves its next try to now.
    waiting = await session.execute(_sql("UPDATE procrastinate_jobs SET scheduled_at = now() WHERE id = :id AND status = 'todo'"),
                                    {"id": job_id})
    await session.commit()
    if not waiting.rowcount:
        await queue.proc_app.job_manager.retry_job_by_id_async(job_id, retry_at=queue.now())
    log.info("job %s: retry now", job_id)
    return (await _jobs(session, "all", "all", [job_id]) or [{}])[0]


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: int, session: AsyncSession = Depends(get_session)):
    await queue.proc_app.job_manager.cancel_job_by_id_async(job_id, abort=True)
    log.info("job %s: cancelled", job_id)
    return (await _jobs(session, "all", "all", [job_id]) or [{}])[0]
