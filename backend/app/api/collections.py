"""Backfill: the collection routes and the plan page's shapes (mockup mock.js collectionSummary, collectionShape, fileShape)."""
import logging
from collections import Counter
from pathlib import Path

from fastapi import APIRouter, Depends, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import queue
from app.api.shapes import ApiError, check_json, hue_of, iso, media_error, publish_episode
from app.config import get_settings
from app.db import SessionLocal, get_session
from app.events import hub
from app.models import (
    Anime,
    AnimeEpisode,
    AnimeEpisodeMedia,
    AnimeSeason,
    AnimeSeasonRelease,
    Collection,
    CollectionFile,
    Torrent,
)
from app.services import collections, convert, library, llm, media, pipeline, titles
from app.services.engine import engine

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)

# an episode's state → its file's state on the plan page
FILE_STATE = {"queued": "waiting", "downloading": "downloading", "checking": "checking", "waiting_convert": "waiting_convert",
              "converting": "converting", "importing": "importing", "in_library": "in_library", "failed": "failed"}
ACTION = {"none": "rename", "transcode": "transcode", "burn_in": "convert", "convert_burn_in": "convert_zh", "hold": "hold"}


def kind_of(source: str | None, language: str | None) -> str:
    """'track:zh-Hant', 'file:zh-Hans', 'picture': a quick setting names a kind of subtitle, not a track number."""
    return "picture" if source == "burned_in" else f"{source}:{language}"


def _error(e: collections.CollectionError) -> ApiError:
    return ApiError(e.code, e.status, **e.detail)


class Loaded:
    """One collection and everything its page shows, loaded in a few queries."""

    def __init__(self, c, release, season, anime, episodes, media_rows, torrent, ai, retries):
        self.c, self.release, self.season, self.anime = c, release, season, anime
        self.episodes = episodes          # episode number → AnimeEpisode
        self.media = media_rows           # episode id → AnimeEpisodeMedia
        self.torrent, self.ai, self.retries = torrent, ai, retries
        self.files = [f for f in c.files if f.collection_file_role_code == "episode"]
        self.by_id = {f.id: f for f in c.files}


async def load(session: AsyncSession, collection_id: int) -> Loaded:
    c = await session.scalar(select(Collection).where(Collection.id == collection_id)
                             .options(selectinload(Collection.files).selectinload(CollectionFile.subtitles)))
    if c is None:
        raise ApiError("not_found", 404)
    release = await session.get(AnimeSeasonRelease, c.anime_season_release_id)
    season = await session.get(AnimeSeason, release.anime_season_id)
    anime = await session.get(Anime, season.anime_id)
    eps = {e.episode_number: e for e in (await session.scalars(select(AnimeEpisode).where(AnimeEpisode.anime_season_id == season.id))).all()}
    linked = [f.anime_episode_id for f in c.files if f.anime_episode_id]
    media_rows = {m.anime_episode_id: m for m in (await session.scalars(select(AnimeEpisodeMedia).options(selectinload(AnimeEpisodeMedia.checks))
                                                                         .where(AnimeEpisodeMedia.anime_episode_id.in_(linked)))).all()} if linked else {}
    torrent = await session.scalar(select(Torrent).where(Torrent.anime_season_release_id == release.id))
    from sqlalchemy import text
    waiting = [i for i, m in media_rows.items() if m.error_reason_code]
    retries = {r.episode_id: r.scheduled_at for r in (await session.execute(text(
        "SELECT (args->>'episode_id')::int AS episode_id, scheduled_at FROM procrastinate_jobs "
        "WHERE task_name = 'convert_episode' AND status = 'todo' AND (args->>'episode_id')::int = ANY(:ids)"), {"ids": waiting})).all()} \
        if waiting else {}
    return Loaded(c, release, season, anime, eps, media_rows, torrent, await llm.ai_on(session), retries)


def option_json(d: Loaded, o) -> dict:
    hint = titles.parse(d.release.title).subtitles if o.subtitle_source_code == "burned_in" else None
    label = (f"#{o.track_number} {o.title or ''}".strip() if o.subtitle_source_code == "track" else o.title)
    detail = (o.format or "").upper() or None
    return {"id": str(o.id), "from": o.subtitle_source_code, "language": o.subtitle_language_code, "label": label, "detail": detail,
            "sample": f"「{o.sample_line}」" if o.sample_line else None, "hint": hint,
            "kind": kind_of(o.subtitle_source_code, o.subtitle_language_code)}


def _pick(d: Loaded, f: CollectionFile) -> dict:
    o, who, confirmed = collections.picked_option(d.c, f)
    source = "you" if f.chosen_collection_file_subtitle_id else "quick" if d.c.quick_subtitle_source_code else "suggested"
    confidence = 1.0 if who == "you" and source != "suggested" else float(f.suggestion_confidence or 0)
    out = {"id": str(o.id) if o else None, "source": source, "decidedBy": who, "confidence": confidence, "confirmed": confirmed}
    if source == "quick" and o is None:
        out["missing"] = True
    return out


def _plan_of(f: CollectionFile, o, who: str) -> str:
    if o is None or not f.video_codec:
        return "hold"
    language = "zh-Hant" if o.subtitle_source_code == "burned_in" and who == "you" else o.subtitle_language_code
    return media.plan_for(f.video_codec, f.video_bit_depth or 8, o.subtitle_source_code, language)


def _conflicts(d: Loaded) -> set[int]:
    count = Counter(f.episode_number for f in d.files if collections.is_picked(f))
    return {f.id for f in d.files if collections.is_picked(f) and count[f.episode_number] > 1}


def _have(d: Loaded, f: CollectionFile) -> bool:
    ep = d.episodes.get(f.episode_number)
    return bool(ep and ep.anime_episode_state_code == "in_library" and f.anime_episode_id != ep.id)


def _state(d: Loaded, f: CollectionFile) -> str:
    ep = next((e for e in d.episodes.values() if e.id == f.anime_episode_id), None) if f.anime_episode_id else None
    if ep is None or d.c.collection_state_code in ("reading", "analysing", "ready"):
        return f.collection_file_state_code
    if ep.anime_episode_state_code == "needs_review":
        m = d.media.get(ep.id)
        return "check_failed" if m and (check_json(m.checks) or {}).get("ok") is False else "failed"
    return FILE_STATE.get(ep.anime_episode_state_code, f.collection_file_state_code)


def _better(d: Loaded, f: CollectionFile, m) -> dict | None:
    """After a failed in-sync check: the other option that sits on the speech, Traditional first."""
    if m is None:
        return None
    sync = next((c for c in m.checks if c.media_check_type_code == "sync"), None)
    if sync is None or sync.passed is not False:
        return None
    o, _, _ = collections.picked_option(d.c, f)
    others = [x for x in f.subtitles if x.sync_match is not None and (o is None or x.id != o.id) and float(x.sync_match) >= 0.6]
    others.sort(key=lambda x: (x.subtitle_language_code != "zh-Hant", -float(x.sync_match)))
    if not others:
        return None
    x = others[0]
    return {"id": str(x.id), "label": option_json(d, x)["label"], "language": x.subtitle_language_code, "match": float(x.sync_match)}


def _library_path(d: Loaded, f: CollectionFile, plan: str) -> str | None:
    ep = d.episodes.get(f.episode_number)
    if ep is None:
        return None
    ext = Path(f.path).suffix if plan == "none" else ".mp4"
    return str(library.episode_path(d.anime.library_folder, d.anime.name_en, d.season.season_number, [ep.episode_number], [ep.title],
                                    library.quality_of(d.release.title), ext))


def file_json(d: Loaded, f: CollectionFile, conflicts: set[int]) -> dict:
    o, who, confirmed = collections.picked_option(d.c, f)
    plan = _plan_of(f, o, who)
    ep = d.episodes.get(f.episode_number)
    m = d.media.get(f.anime_episode_id) if f.anime_episode_id else None
    have = _have(d, f)
    skip = f.skipped_by_user or f.episode_number is None
    action = "skip" if skip else "skip_have" if have and not d.c.replace_existing else "pick" if not confirmed else ACTION[plan]
    state = _state(d, f)
    if d.c.collection_state_code == "ready":
        state = "skipped" if action in ("skip", "skip_have") else "planned"
    live = convert.live.get(f.anime_episode_id, {}) if state == "converting" else {}
    check = check_json(m.checks) if m and m.checks else None
    if check is not None:
        check["better"] = _better(d, f, m)
    error = media_error(m) or ({"code": "no_chinese_subtitles", "detail": {}} if state == "failed" and m and m.media_plan_code == "hold" else None)
    suggested = {"id": str(f.suggested_collection_file_subtitle_id) if f.suggested_collection_file_subtitle_id else None,
                 "decidedBy": f.suggestion_decision_maker_code or "code",
                 "confidence": float(f.suggestion_confidence or 0), "note": f.suggestion_note}
    sug_option = next((x for x in f.subtitles if x.id == f.suggested_collection_file_subtitle_id), None)
    if sug_option is not None and sug_option.subtitle_source_code == "burned_in" and suggested["decidedBy"] == "you":
        suggested["reason"], suggested["hint"] = "title_only", titles.parse(d.release.title).subtitles
    progress = 1.0 if state in ("checking", "waiting_convert", "converting", "importing", "in_library", "check_failed") else 0.0
    if state == "downloading" and d.torrent is not None:
        progress = engine.file_fraction(d.torrent.id, f.file_index)
    return {
        "id": f.id, "path": f.path, "name": Path(f.path).name, "sizeBytes": f.size_bytes, "season": d.season.season_number,
        "episode": f.episode_number, "episodeTitle": ep.title if ep and not skip else None,
        "decidedBy": f.episode_decision_maker_code or "code", "confidence": float(f.episode_confidence or 0),
        "confirmed": f.episode_decision_maker_code == "you", "have": have,
        "options": [option_json(d, x) for x in f.subtitles], "pick": _pick(d, f), "suggested": suggested,
        "override": str(f.chosen_collection_file_subtitle_id) if f.chosen_collection_file_subtitle_id else None,
        "check": check, "kept": bool(m and m.kept_as_is), "conflict": f.id in conflicts, "action": action, "state": state,
        "progress": progress, "step": m.convert_step_code if m else None, "convertProgress": float(m.convert_progress or 0) if m else 0,
        "fps": live.get("fps"), "etaSeconds": live.get("etaSeconds"), "error": error,
        "nextRetryAt": iso(d.retries.get(f.anime_episode_id)) if m and m.error_reason_code else None,
        "libraryPath": None if action == "skip" else _library_path(d, f, plan),
    }


def _anime_json(d: Loaded) -> dict:
    a = d.anime
    premiere = min((e.air_date for e in d.episodes.values() if e.air_date), default=None)
    return {"animeId": a.id, "tmdbId": a.tmdb_id, "tvdbId": a.tvdb_id, "nameZh": a.name_zh, "nameOriginal": a.name_original,
            "nameEn": a.name_en, "year": a.first_air_year, "hue": hue_of(a.id), "season": d.season.season_number,
            "episodeCount": len(d.episodes), "premiere": iso(premiere)}


WEIGHT = {"in_library": 1, "importing": 0.97, "check_failed": 0.95, "waiting_convert": 0.5, "checking": 0.5, "failed": 0.5}


def summary_json(d: Loaded, files: list[dict] | None = None) -> dict:
    c = d.c
    files = files if files is not None else [file_json(d, f, _conflicts(d)) for f in d.files]
    picked = [f for f in files if f["action"] not in ("skip", "skip_have")]
    by = lambda *states: sum(1 for f in picked if f["state"] in states)  # noqa: E731
    eps = sorted(f["episode"] for f in picked if f["episode"])

    def weight(f):
        if f["state"] == "converting":
            return 0.5 + 0.45 * f["convertProgress"]
        if f["state"] == "downloading":
            return 0.5 * f["progress"]
        return WEIGHT.get(f["state"], 0)

    helpers = [x for x in c.files if x.collection_file_role_code == "subtitles"]
    active = next((f for f in picked if f["state"] == "converting"), None) or next((f for f in picked if f["state"] == "downloading" and f["progress"] > 0), None)
    group = titles.group_of(d.release.title)
    return {
        "id": c.id, "title": d.release.title, "short": _short(d.release.title), "team": group, "state": c.collection_state_code,
        "step": c.collection_step_code, "error": {"code": c.error_reason_code, "detail": {}} if c.error_reason_code else None,
        "anime": _anime_json(d), "episodeRange": [eps[0], eps[-1]] if eps else None,
        "counts": {"episodes": len(picked), "inLibrary": by("in_library"), "converting": by("converting"), "waitingConvert": by("waiting_convert"),
                   "downloading": by("downloading", "waiting"), "checking": by("checking", "importing"), "failed": by("failed"),
                   "checkFailed": by("check_failed")},
        "progress": 1 if c.collection_state_code == "done" else (sum(weight(f) for f in picked) / len(picked) if picked else 0),
        "totalFiles": len(c.files), "totalBytes": sum(x.size_bytes for x in c.files),
        "pickedFiles": len(picked) + (len(helpers) if picked else 0),
        "pickedBytes": sum(f["sizeBytes"] for f in picked) + (sum(x.size_bytes for x in helpers) if picked else 0),
        "active": {"episode": active["episode"], "state": active["state"],
                   "progress": active["convertProgress"] if active["state"] == "converting" else active["progress"]} if active else None,
        "addedAt": iso(c.created_time), "finishedAt": iso(c.updated_time) if c.collection_state_code == "done" else None,
        "aiReadsFolders": d.ai, "layout": layout_of(d),
    }


def layout_of(d: Loaded) -> str:
    """What most files' suggested subtitles are: tracks in the video, files beside it, or already on the picture."""
    sources = Counter(o.subtitle_source_code for f in d.files for o in f.subtitles if o.id == f.suggested_collection_file_subtitle_id)
    top = sources.most_common(1)[0][0] if sources else "burned_in"
    return {"track": "embedded", "file": "external"}.get(top, "burned_in")


def _short(title: str) -> str:
    """The title without the group and the bracketed tags, for a card."""
    t = titles.strip_repost(title)
    t = t.split("]", 1)[1] if t.startswith("[") and "]" in t else t
    return (t.split("[", 1)[0].strip(" -/") or title)[:80]


def shape_json(d: Loaded) -> dict:
    c = d.c
    conflicts = _conflicts(d)
    files = [file_json(d, f, conflicts) for f in d.files]
    summary = summary_json(d, files)
    picked_files = [f for f, j in zip(d.files, files) if j["action"] not in ("skip", "skip_have")]
    first = picked_files[0] if picked_files else (d.files[0] if d.files else None)
    kinds: dict[str, dict] = {}
    for f in d.files:
        if f.skipped_by_user:
            continue
        for o in f.subtitles:
            k = kind_of(o.subtitle_source_code, o.subtitle_language_code)
            kinds.setdefault(k, {"kind": k, "from": o.subtitle_source_code, "language": o.subtitle_language_code, "files": 0})["files"] += 1
    sug = [(f, next((o for o in f.subtitles if o.id == f.suggested_collection_file_subtitle_id), None)) for f in d.files if not f.skipped_by_user]
    count = Counter(kind_of(o.subtitle_source_code, o.subtitle_language_code) for _, o in sug if o)
    top = count.most_common(1)[0][0] if count else None
    lead = sug[0][0] if sug else None
    differs = [{"fileId": f.id, "episode": f.episode_number, "optionId": str(o.id) if o else None,
                "label": option_json(d, o)["label"] if o else None, "note": f.suggestion_note}
               for f, o in sug if f.suggestion_note or (o and kind_of(o.subtitle_source_code, o.subtitle_language_code) != top)]
    helpers = [{"path": x.path, "sizeBytes": x.size_bytes, "role": "subtitles"} for x in c.files if x.collection_file_role_code == "subtitles"]
    groups: dict[tuple, dict] = {}
    for x in c.files:
        if x.collection_file_role_code in ("episode", "subtitles"):
            continue
        folder = str(Path(x.path).parent.name) if Path(x.path).parent.name else ""
        g = groups.setdefault((folder, x.collection_file_role_code), {"folder": folder, "files": 0, "sizeBytes": 0,
                                                                      "kind": x.collection_file_role_code, "samples": []})
        g["files"] += 1
        g["sizeBytes"] += x.size_bytes
        if len(g["samples"]) < 3:
            g["samples"].append(Path(x.path).name)
    t = d.torrent
    st = engine.status(t.id) if t else None
    quick = "suggested" if not c.quick_subtitle_source_code else kind_of(c.quick_subtitle_source_code, c.quick_subtitle_language_code)
    owned = sum(1 for e in d.episodes.values() if e.anime_episode_state_code == "in_library")
    return {
        **summary,
        "anime": {**summary["anime"], "inLibrary": True, "owned": owned},
        "sourceUrl": c.dmhy_page_url, "infoHash": d.release.info_hash,
        "match": {"decidedBy": c.season_decision_maker_code, "confidence": float(c.season_confidence), "note": c.season_note},
        "analysis": {"decidedBy": c.folders_decision_maker_code or "code", "confidence": float(c.folders_confidence or 0), "note": c.folders_note},
        "video": {"codec": first.video_codec, "bitDepth": first.video_bit_depth} if first and first.video_codec else None,
        "audio": first.audio_codec if first else None,
        "plan": next((_plan_of(f, *collections.picked_option(c, f)[:2]) for f, j in zip(d.files, files)
                      if j["action"] not in ("skip", "skip_have")), "none"),
        "quick": {"subtitle": quick}, "quickOptions": list(kinds.values()),
        "suggestion": {"kind": top, "decidedBy": lead.suggestion_decision_maker_code if lead else "code",
                       "confidence": float(lead.suggestion_confidence or 0) if lead else 1, "differs": differs,
                       "needsYou": sum(1 for f, _ in sug if f.suggestion_decision_maker_code == "you")},
        "unresolved": sum(1 for j in files if j["action"] == "pick"),
        "font": get_settings().font_name, "replaceExisting": c.replace_existing,
        "files": files, "helpers": helpers, "skipped": list(groups.values()), "seasonEpisodes": len(d.episodes),
        "torrent": {"id": t.id, "state": st.state if st else t.torrent_state_code, "progress": st.progress if st else float(t.progress),
                    "downRate": st.down_rate if st else 0,
                    "etaSeconds": int((1 - st.progress) * st.size_bytes / st.down_rate) if st and st.down_rate else None}
        if t and c.collection_state_code not in ("reading", "analysing", "ready") else None,
        "conflicts": len(conflicts),
        "unsure": sum(1 for f in d.files if f.episode_decision_maker_code != "you" and not f.skipped_by_user
                      and float(f.episode_confidence or 0) < 0.7),
    }


async def publish(collection_id: int) -> None:
    async with SessionLocal() as session:
        try:
            d = await load(session, collection_id)
        except ApiError:
            return
        hub.publish("collection.updated", shape_json(d))


# --- routes ------------------------------------------------------------------------

@router.get("/collections")
async def list_collections(tmdbId: int | None = None, seasonNumber: int | None = None, session: AsyncSession = Depends(get_session)):
    stmt = select(Collection.id).join(AnimeSeasonRelease, Collection.anime_season_release_id == AnimeSeasonRelease.id) \
        .join(AnimeSeason, AnimeSeason.id == AnimeSeasonRelease.anime_season_id).join(Anime, Anime.id == AnimeSeason.anime_id)
    if tmdbId is not None:
        stmt = stmt.where(Anime.tmdb_id == tmdbId)
    if seasonNumber is not None:
        stmt = stmt.where(AnimeSeason.season_number == seasonNumber)
    ids = (await session.scalars(stmt.order_by(Collection.created_time.desc()))).all()
    return [summary_json(await load(session, i)) for i in ids]


@router.get("/collections/{collection_id}")
async def get_collection(collection_id: int, session: AsyncSession = Depends(get_session)):
    return shape_json(await load(session, collection_id))


@router.post("/collections")
async def add_collection(request: Request, session: AsyncSession = Depends(get_session)):
    if request.headers.get("content-type", "").startswith("multipart/"):
        form = await request.form()
        upload = form.get("torrentFile")
        if not isinstance(upload, UploadFile) and not hasattr(upload, "read"):
            raise ApiError("invalid_torrent")
        body = {"torrentFile": await upload.read(), "tmdbId": form.get("tmdbId"), "seasonNumber": form.get("seasonNumber"),
                "overrideAllFiles": form.get("overrideAllFiles") in ("true", "1")}
    else:
        body = await request.json()
    as_int = lambda v: int(v) if v not in (None, "", "null") else None  # noqa: E731
    try:
        c = await collections.add(session, url=body.get("url"), release_id=as_int(body.get("releaseId")),
                                  torrent_file=body.get("torrentFile"), tmdb_id=as_int(body.get("tmdbId")),
                                  season_number=as_int(body.get("seasonNumber")), replace_existing=body.get("overrideAllFiles") is True)
    except collections.CollectionError as e:
        raise _error(e)
    await session.commit()
    log.info("collection %s added: %s", c.id, body.get("url") or body.get("releaseId") or "a .torrent file")
    await queue.defer("read_collection", lock=f"read-{c.id}", serial=queue.READ_SERIAL, collection_id=c.id)
    out = summary_json(await load(session, c.id))
    hub.publish("collection.updated", out)
    return out


class FilePatch(BaseModel):
    id: int
    season: int | None = None
    episode: int | None = None
    skip: bool | None = None
    subtitle: str | None = None
    model_config = {"extra": "allow"}


class CollectionPatch(BaseModel):
    replaceExisting: bool | None = None
    quick: dict | None = None
    useSuggestion: bool | None = None
    files: list[FilePatch] | None = None


@router.patch("/collections/{collection_id}")
async def update_collection(collection_id: int, patch: CollectionPatch, session: AsyncSession = Depends(get_session)):
    d = await load(session, collection_id)
    c = d.c
    if c.collection_state_code != "ready":
        raise ApiError("collection_started", 409)
    if patch.replaceExisting is not None:
        c.replace_existing = patch.replaceExisting
    if patch.quick and patch.quick.get("subtitle"):
        kind = patch.quick["subtitle"]
        if kind == "suggested":
            c.quick_subtitle_source_code = c.quick_subtitle_language_code = None
        elif kind == "picture":
            c.quick_subtitle_source_code, c.quick_subtitle_language_code = "burned_in", None
        else:
            source, _, language = kind.partition(":")
            c.quick_subtitle_source_code, c.quick_subtitle_language_code = source, language or None
    if patch.useSuggestion:
        c.quick_subtitle_source_code = c.quick_subtitle_language_code = None
        for f in d.files:
            f.chosen_collection_file_subtitle_id = None
    for p in patch.files or []:
        f = d.by_id.get(p.id)
        if f is None or f.collection_file_role_code != "episode":
            continue
        if p.skip is not None:
            f.skipped_by_user = p.skip
            f.collection_file_state_code = "skipped" if p.skip else "planned"
        if p.episode is not None:
            if p.episode not in d.episodes:
                raise ApiError("invalid_request", episode=p.episode)
            f.episode_number, f.episode_decision_maker_code, f.episode_confidence = p.episode, "you", 1
            f.skipped_by_user, f.collection_file_state_code = False, "planned"
        if "subtitle" in p.model_fields_set:
            ids = {str(o.id): o.id for o in f.subtitles}
            f.chosen_collection_file_subtitle_id = ids.get(p.subtitle) if p.subtitle else None
    await session.commit()
    out = shape_json(await load(session, collection_id))
    hub.publish("collection.updated", out)
    return out


@router.post("/collections/{collection_id}/start")
async def start_collection(collection_id: int, session: AsyncSession = Depends(get_session)):
    d = await load(session, collection_id)
    try:
        whole = await collections.start(session, d.c)
    except collections.CollectionError as e:
        raise _error(e)
    t = await collections.torrent_of(session, d.c)
    log.info("collection %s started, replace existing files: %s", collection_id, d.c.replace_existing)
    for index in whole:
        await queue.collection_file_finished(t.id, index)
    out = shape_json(await load(session, collection_id))
    hub.publish("collection.updated", out)
    from app.api.downloads import torrent_rows
    rows = await torrent_rows(session, [t.id])
    if rows:
        hub.publish("torrent.updated", rows[0])
    return out


@router.delete("/collections/{collection_id}")
async def remove_collection(collection_id: int, deleteData: bool = True, session: AsyncSession = Depends(get_session)):
    """The files already in the library stay; episodes still on their way go back to wanted, or to in the library when
    the collection was replacing a file that is still there."""
    d = await load(session, collection_id)
    t = d.torrent
    touched = []
    for f in d.files:
        ep = next((e for e in d.episodes.values() if e.id == f.anime_episode_id), None) if f.anime_episode_id else None
        if ep is None or ep.anime_episode_state_code == "in_library":
            continue
        await session.execute(delete(AnimeEpisodeMedia).where(AnimeEpisodeMedia.anime_episode_id == ep.id))
        ep.anime_episode_state_code = "in_library" if ep.file_path else "wanted"
        touched.append(ep.id)
    if t is not None:
        engine.remove(t.id, delete_files=deleteData)
        await session.delete(t)
    release = d.release
    await session.delete(d.c)
    if release.release_source_code == "collection":
        await session.flush()
        await session.delete(release)
    await session.commit()
    log.info("collection %s removed, %s; episodes back: %s", collection_id,
             "its /downloads copy deleted" if deleteData else "its /downloads copy kept", touched)
    collections.remove_work(collection_id)
    if t is not None:
        hub.publish("torrent.removed", {"id": t.id})
    for episode_id in touched:
        await publish_episode(session, episode_id)
    hub.publish("collection.removed", {"id": collection_id, "deleteData": deleteData})
    return {"ok": True}


async def _file(session: AsyncSession, collection_id: int, file_id: int) -> tuple[Loaded, CollectionFile, AnimeEpisode]:
    d = await load(session, collection_id)
    f = d.by_id.get(file_id)
    ep = await session.get(AnimeEpisode, f.anime_episode_id) if f and f.anime_episode_id else None
    if f is None or ep is None:
        raise ApiError("not_found", 404)
    return d, f, ep


async def _after(session: AsyncSession, collection_id: int, episode_id: int) -> dict:
    await publish_episode(session, episode_id)
    out = shape_json(await load(session, collection_id))
    hub.publish("collection.updated", out)
    return out


@router.post("/collections/{collection_id}/files/{file_id}/retry")
async def retry_collection_file(collection_id: int, file_id: int, session: AsyncSession = Depends(get_session)):
    _, _, ep = await _file(session, collection_id, file_id)
    job = await pipeline.retry(session, ep)
    if job is None:
        raise ApiError("invalid_request")
    await queue.queue_media(job, ep.id, priority=pipeline.COLLECTION_PRIORITY)
    return await _after(session, collection_id, ep.id)


class SubtitleIn(BaseModel):
    subtitle: str


@router.post("/collections/{collection_id}/files/{file_id}/subtitle")
async def repick_collection_file(collection_id: int, file_id: int, body: SubtitleIn, session: AsyncSession = Depends(get_session)):
    """After a failed check: check and convert this episode again with another subtitle."""
    _, f, ep = await _file(session, collection_id, file_id)
    chosen = next((o.id for o in f.subtitles if str(o.id) == body.subtitle), None)
    if chosen is None:
        raise ApiError("not_found", 404)
    if ep.anime_episode_state_code not in ("needs_review", "failed", "waiting_convert"):
        raise ApiError("invalid_request")
    f.chosen_collection_file_subtitle_id = chosen
    ep.anime_episode_state_code = "checking"
    await session.commit()
    await queue.queue_media("check_media", ep.id)
    return await _after(session, collection_id, ep.id)


@router.post("/collections/{collection_id}/files/{file_id}/keep")
async def keep_collection_file(collection_id: int, file_id: int, session: AsyncSession = Depends(get_session)):
    _, _, ep = await _file(session, collection_id, file_id)
    if not await pipeline.keep(session, ep):
        raise ApiError("invalid_request")
    t = await pipeline.torrent_of(session, ep)
    await queue.queue_media("import_episode", ep.id, t.id if t else None)
    return await _after(session, collection_id, ep.id)
