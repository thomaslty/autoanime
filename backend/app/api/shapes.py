"""The JSON the screens read, in the shapes of mockup/autoanime-revamp/src/api/mock.js (camelCase)."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import (
    Anime,
    AnimeEpisode,
    AnimeEpisodeMedia,
    DataMigrationStep,
    AnimeEpisodeEvent,
    AnimeSeason,
    AnimeSeasonLink,
    AnimeSeasonRelease,
    AnimeTvdbSeason,
    CollectionFile,
    Collection,
    Subgroup,
    Torrent,
)
from app.services import convert, images, library, media as media_service, titles
from app.services.engine import engine


class ApiError(HTTPException):
    def __init__(self, code: str, status: int = 400, **detail):
        super().__init__(status_code=status, detail={"code": code, "detail": detail})


def iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value else None


def hue_of(n: int) -> int:
    return (n * 47) % 360


def now() -> datetime:
    return datetime.now(timezone.utc)


def group_name(g: Subgroup | None, fallback: str | None = None) -> str:
    if g is None:
        return fallback or "自訂"
    return g.name or f"dmhy team {g.dmhy_team_id}"


def release_json(r: AnimeSeasonRelease, episode_number: int | None, groups: dict[int, Subgroup]) -> dict:
    g = groups.get(r.subgroup_id) if r.subgroup_id else None
    raw = titles.group_of(r.title)
    return {"id": r.id, "linkId": r.anime_season_link_id, "group": group_name(g, raw or ("手動" if r.release_source_code in ("magnet", "torrent") else None)),
            "title": r.title, "episode": episode_number, "rssNumber": r.rss_episode_number, "infoHash": r.info_hash,
            "sizeBytes": r.size_bytes, "pubDate": iso(r.published_time), "source": r.release_source_code}


def link_error(link: AnimeSeasonLink) -> dict | None:
    if not link.error_reason_code:
        return None
    detail = {"status": link.error_http_status_number} if link.error_http_status_number else {}
    return {"code": link.error_reason_code, "detail": detail}


def torrent_error(t: Torrent | None) -> dict | None:
    if t is None or not t.error_reason_code:
        return None
    from app.config import get_settings
    return {"code": t.error_reason_code, "detail": {"path": str(get_settings().downloads_dir), "message": t.error_message}}


class SeasonData:
    """Everything one season's screens need, loaded in a few queries."""

    def __init__(self, season: AnimeSeason, episodes, links, releases, torrents, events, groups, media=None, retries=None, collected=None):
        self.season, self.episodes, self.links, self.releases = season, episodes, links, releases
        self.torrents = torrents  # release id → Torrent
        self.events = events      # episode id → [event]
        self.groups = groups
        self.media = media or {}      # episode id → AnimeEpisodeMedia (with its checks)
        self.retries = retries or {}  # episode id → when the convert tries again
        self.collected = collected or {}  # episode id → (collection id, its release id, the file's index in the torrent)


async def load_groups(session: AsyncSession) -> dict[int, Subgroup]:
    return {g.id: g for g in (await session.scalars(select(Subgroup))).all()}


async def load_seasons(session: AsyncSession, season_ids: list[int], groups=None) -> dict[int, SeasonData]:
    if not season_ids:
        return {}
    groups = groups if groups is not None else await load_groups(session)
    seasons = {s.id: s for s in (await session.scalars(select(AnimeSeason).where(AnimeSeason.id.in_(season_ids)))).all()}
    eps, links, rels = defaultdict(list), defaultdict(list), defaultdict(list)
    for e in (await session.scalars(select(AnimeEpisode).where(AnimeEpisode.anime_season_id.in_(season_ids)).order_by(AnimeEpisode.episode_number))).all():
        eps[e.anime_season_id].append(e)
    for l in (await session.scalars(select(AnimeSeasonLink).where(AnimeSeasonLink.anime_season_id.in_(season_ids)).order_by(AnimeSeasonLink.position))).all():
        links[l.anime_season_id].append(l)
    all_rels = (await session.scalars(select(AnimeSeasonRelease).where(AnimeSeasonRelease.anime_season_id.in_(season_ids)))).all()
    for r in all_rels:
        rels[r.anime_season_id].append(r)
    rel_ids = [r.id for r in all_rels]
    torrents = {t.anime_season_release_id: t for t in (await session.scalars(select(Torrent).where(Torrent.anime_season_release_id.in_(rel_ids)))).all()} if rel_ids else {}
    ep_ids = [e.id for v in eps.values() for e in v]
    events = defaultdict(list)
    media, retries, collected = {}, {}, {}
    if ep_ids:
        collected = {f.anime_episode_id: (c.id, c.anime_season_release_id, f.file_index) for f, c in (await session.execute(
            select(CollectionFile, Collection).join(Collection, Collection.id == CollectionFile.collection_id)
            .where(CollectionFile.anime_episode_id.in_(ep_ids)))).all()}
        for ev in (await session.scalars(select(AnimeEpisodeEvent).where(AnimeEpisodeEvent.anime_episode_id.in_(ep_ids)).order_by(AnimeEpisodeEvent.created_time))).all():
            events[ev.anime_episode_id].append(ev)
        media = {m.anime_episode_id: m for m in (await session.scalars(select(AnimeEpisodeMedia).options(selectinload(AnimeEpisodeMedia.checks), selectinload(AnimeEpisodeMedia.subtitles))
                                                                        .where(AnimeEpisodeMedia.anime_episode_id.in_(ep_ids)))).all()}
        waiting = [i for i, m in media.items() if m.error_reason_code]
        if waiting:
            retries = {r.episode_id: r.scheduled_at for r in (await session.execute(text(
                "SELECT (args->>'episode_id')::int AS episode_id, scheduled_at FROM procrastinate_jobs "
                "WHERE task_name = 'convert_episode' AND status = 'todo' AND (args->>'episode_id')::int = ANY(:ids)"),
                {"ids": waiting})).all()}
    return {sid: SeasonData(seasons[sid], eps[sid], links[sid], rels[sid], torrents, events, groups, media, retries, collected)
            for sid in season_ids if sid in seasons}


def check_json(checks) -> dict | None:
    """The checks after converting: {traditional, sync, picture, ok}, each {ok, by, …} or {skipped: reason}."""
    if not checks:
        return None
    out = {}
    for c in checks:
        if c.media_check_skip_reason_code:
            out[c.media_check_type_code] = {"skipped": c.media_check_skip_reason_code}
            continue
        one = {"ok": c.passed, "by": c.decision_maker_code, "note": c.note}
        if c.confidence is not None:
            one["confidence"] = float(c.confidence)
        if c.media_check_type_code == "sync" and c.sync_offset_seconds is not None:
            one["offset"], one["match"] = float(c.sync_offset_seconds), float(c.sync_match or 0)
        out[c.media_check_type_code] = one
    out["ok"] = all(c.passed is not False for c in checks)
    return out


def media_json(m: AnimeEpisodeMedia | None, state: str, next_retry=None) -> dict | None:
    """What the check found in an episode's file, and what the convert is doing (MediaLine.jsx)."""
    if m is None:
        return None
    live = convert.live.get(m.anime_episode_id, {}) if state == "converting" else {}
    return {
        "video": {"codec": m.video_codec, "bitDepth": m.video_bit_depth} if m.video_codec else None,
        "audio": m.audio_codec,
        "subtitles": {"from": m.subtitle_source_code or "none", "language": m.subtitle_language_code, "label": m.subtitle_title,
                      "decidedBy": m.subtitle_decision_maker_code or "code",
                      "confidence": float(m.subtitle_confidence) if m.subtitle_confidence is not None else None,
                      "note": m.subtitle_note},
        "plan": m.media_plan_code, "step": m.convert_step_code, "progress": float(m.convert_progress or 0),
        "fps": live.get("fps"), "etaSeconds": live.get("etaSeconds"),
        "error": {"code": m.error_reason_code, "detail": {"message": m.error_message}} if m.error_reason_code else None,
        "nextRetryAt": iso(next_retry) if m.error_reason_code and state == "waiting_convert" else None,
        "converted": m.media_plan_code in ("transcode", "burn_in", "convert_burn_in") and state == "in_library",
        "done": state == "in_library", "kept": m.kept_as_is, "check": check_json(m.checks),
    }


CHINESE = ("zh-Hans", "zh-Hant")


def subtitles_found(m: AnimeEpisodeMedia | None, rel: AnimeSeasonRelease | None) -> dict | None:
    """The tracks the check read in the file; before that, the tracks the release title says are inside it."""
    if m is not None and m.subtitles:
        return {"from": "file", "hint": None,
                "languages": sorted({s.subtitle_language_code for s in m.subtitles if s.subtitle_language_code in CHINESE})}
    read = media_service.title_subtitles(rel.title) if rel else None
    if read and read.source == "track":
        return {"from": "title", "hint": read.hint, "languages": read.languages}
    return None


def episode_json(d: SeasonData, ep: AnimeEpisode, library_offline: bool) -> dict:
    by_id = {r.id: r for r in d.releases}
    collected = d.collected.get(ep.id) if ep.anime_season_release_id is None else None
    rel = by_id.get(collected[1] if collected else ep.anime_season_release_id)
    t = d.torrents.get(rel.id) if rel else None
    st = engine.status(t.id) if t else None
    state = ep.anime_episode_state_code
    if library_offline and state in ("in_library", "removed"):
        state = "unknown"
    alternatives = sum(1 for r in d.releases if r.anime_episode_id == ep.id and r.id != ep.anime_season_release_id)
    progress = (st.progress if st else float(t.progress)) if t else (1 if state == "in_library" else 0)
    if collected and t is not None:  # one file of a collection's torrent
        progress = 1 if state not in ("queued", "downloading") else engine.file_fraction(t.id, collected[2])
    return {
        "id": ep.id, "seasonId": ep.anime_season_id, "number": ep.episode_number, "title": ep.title,
        "rssNumber": ep.episode_number + d.season.episode_offset, "airDate": iso(ep.air_date), "state": state,
        "releaseId": ep.anime_season_release_id, "torrentId": t.id if t else None,
        "file": {"path": ep.file_path, "sizeBytes": ep.file_size_bytes} if ep.file_path else None,
        "error": (media_error(d.media.get(ep.id)) or torrent_error(t)) if state == "failed" else None,
        "media": media_json(d.media.get(ep.id), state, d.retries.get(ep.id)),
        "history": [{"at": iso(ev.created_time), "kind": ev.anime_episode_event_type_code, "detail": ev.description} for ev in d.events.get(ep.id, [])],
        "release": {**release_json(rel, ep.episode_number, d.groups), "collectionId": collected[0] if collected else None} if rel else None,
        "alternativesCount": alternatives, "progress": progress,
        "downRate": st.down_rate if st and st.state == "downloading" else 0,
        "subtitle": ep.subtitle_choice_code, "subtitlesFound": subtitles_found(d.media.get(ep.id), rel),
    }


def media_error(m: AnimeEpisodeMedia | None) -> dict | None:
    return {"code": m.error_reason_code, "detail": {"message": m.error_message}} if m is not None and m.error_reason_code else None


# Between the download and the library: shown with the downloads, never as missing.
IN_PROGRESS = ("downloading", "queued", "checking", "waiting_convert", "converting", "importing")


def summary_json(d: SeasonData, today: date | None = None) -> dict:
    today = today or date.today()
    eps = d.episodes
    aired = [e for e in eps if e.anime_episode_state_code != "not_aired"]
    owned = sum(1 for e in eps if e.anime_episode_state_code == "in_library")
    nxt = next((e for e in eps if e.anime_episode_state_code == "not_aired"), None)
    attention = None
    review = next((e for e in eps if e.anime_episode_state_code == "needs_review"), None)
    convert_failed = next((e for e in eps if e.anime_episode_state_code == "failed" and media_error(d.media.get(e.id))), None)
    if any(l.error_reason_code for l in d.links):
        attention = {"code": "feed_error"}
    elif review:
        failed_check = (check_json(d.media[review.id].checks) or {}).get("ok") is False if review.id in d.media else False
        attention = {"code": "check_failed" if failed_check else "needs_review", "detail": {"episode": review.episode_number}}
    elif convert_failed:
        attention = {"code": "convert_failed", "detail": {"episode": convert_failed.episode_number}}
    elif any(e.anime_episode_state_code == "failed" for e in eps):
        attention = {"code": "download_failed"}
    elif d.season.download_mode_code == "auto" and not d.links and any(e.anime_episode_state_code == "wanted" for e in eps):
        attention = {"code": "no_link"}
    elif d.season.download_mode_code == "auto" and d.links:
        late = next((e for e in eps if e.anime_episode_state_code == "wanted" and e.air_date and (today - e.air_date).days > 2), None)
        if late:
            attention = {"code": "no_match", "detail": {"episode": late.episode_number}}
    return {"aired": len(aired), "owned": owned, "total": len(eps),
            "downloading": sum(1 for e in eps if e.anime_episode_state_code in IN_PROGRESS),
            "nextEpisode": {"number": nxt.episode_number, "airDate": iso(nxt.air_date)} if nxt else None, "attention": attention}


def link_json(d: SeasonData, link: AnimeSeasonLink) -> dict:
    g = d.groups.get(link.subgroup_id) if link.subgroup_id else None
    items = [r for r in d.releases if r.anime_season_link_id == link.id]
    return {"id": link.id, "position": link.position, "url": link.url, "keyword": link.keyword, "group": group_name(g),
            "teamId": g.dmhy_team_id if g else None, "filter": link.episode_filter,
            "status": "error" if link.error_reason_code else "ok", "lastFetchedAt": iso(link.last_fetched_time),
            "itemCount": len(items), "matchedCount": sum(1 for r in items if r.anime_episode_id), "error": link_error(link)}


def season_json(d: SeasonData, library_offline: bool, suggested_offset: int | None = None) -> dict:
    s = d.season
    packs = []
    for r in d.releases:
        p = titles.parse(r.title)
        if p.is_pack:
            g = d.groups.get(r.subgroup_id) if r.subgroup_id else None
            packs.append({"id": r.id, "title": r.title, "group": group_name(g, p.group), "range": list(p.episode_range),
                          "sizeBytes": r.size_bytes, "pubDate": iso(r.published_time)})
    premiere = min((e.air_date for e in d.episodes if e.air_date), default=None)
    reads = [media_service.title_subtitles(r.title) for r in d.releases]
    languages = sorted({lang for read in reads if read.source == "track" for lang in read.languages})
    return {"id": s.id, "animeId": s.anime_id, "number": s.season_number, "episodeCount": len(d.episodes),
            "premiere": iso(premiere), "mode": s.download_mode_code, "offset": s.episode_offset,
            "subtitle": s.subtitle_choice_code, "subtitleLanguages": languages,
            "offsetSuggested": s.episode_offset if suggested_offset is None else suggested_offset,
            "lastCheckedAt": iso(s.last_checked_time), "links": [link_json(d, l) for l in d.links], "packs": packs,
            "summary": summary_json(d), "episodes": [episode_json(d, e, library_offline) for e in d.episodes]}


def airing_of(anime: Anime, seasons: list[SeasonData], last_tvdb: AnimeTvdbSeason | None = None) -> str:
    eps = [e for d in seasons for e in d.episodes]
    if not eps and last_tvdb is not None:
        # nothing tracked: TheTVDB's last season says it, a week per episode from its first air date
        start, today = last_tvdb.first_air_date, date.today()
        if not start or start > today:
            return "upcoming"
        if (today - start).days < 7 * (last_tvdb.episode_count + 1):
            return "airing"
        return "ended" if anime.anime_status_code == "ended" else "between"
    if not any(e.anime_episode_state_code != "not_aired" for e in eps):
        return "upcoming"
    for d in seasons:
        states = {e.anime_episode_state_code for e in d.episodes}
        if "not_aired" in states and states - {"not_aired"}:
            return "airing"
    return "ended" if anime.anime_status_code == "ended" else "between"


def files_of(seasons: list[SeasonData]) -> dict:
    eps = [e for d in seasons for e in d.episodes if e.anime_episode_state_code not in ("not_aired", "skipped")]
    owned = sum(1 for e in eps if e.anime_episode_state_code == "in_library")
    downloading = sum(1 for e in eps if e.anime_episode_state_code in IN_PROGRESS)
    missing = len(eps) - owned - downloading
    state = None if not eps else "missing" if missing > 0 else "downloading" if downloading else "complete"
    return {"aired": len(eps), "owned": owned, "downloading": downloading, "missing": missing, "state": state}


def anime_fields(a: Anime) -> dict:
    return {"id": a.id, "tmdbId": a.tmdb_id, "tvdbId": a.tvdb_id, "nameZh": a.name_zh, "nameOriginal": a.name_original,
            "nameEn": a.name_en, "year": a.first_air_year, "hue": hue_of(a.id), "posterUrl": images.poster_src(a.poster_url),
            "status": a.anime_status_code, "folder": a.library_folder, "overview": a.overview}


def card_json(a: Anime, seasons: list[SeasonData], tvdb_seasons: list[AnimeTvdbSeason]) -> dict:
    """seasons: the tracked ones; tvdb_seasons: every season TheTVDB lists, by number, so seasonCount counts untracked ones."""
    latest = seasons[-1] if seasons else None
    numbers = {t.season_number for t in tvdb_seasons} | {d.season.season_number for d in seasons if d.season.season_number > 0}
    return {**anime_fields(a), "airing": airing_of(a, seasons, tvdb_seasons[-1] if tvdb_seasons else None), "files": files_of(seasons),
            "mode": latest.season.download_mode_code if latest else None, "seasonCount": len(numbers),
            "trackedCount": len(seasons),
            "latestSeason": latest.season.season_number if latest else None,
            "summary": summary_json(latest) if latest else {"aired": 0, "owned": 0, "total": 0, "downloading": 0, "nextEpisode": None, "attention": None}}


async def library_offline(session: AsyncSession) -> bool:
    has_files = await session.scalar(select(func.count()).select_from(AnimeEpisode).where(AnimeEpisode.anime_episode_state_code == "in_library"))
    return not library.root_reachable(expect_files=bool(has_files))


def seeding_ends_at(t: Torrent, days: int) -> str | None:
    return iso(t.seed_start_time + timedelta(days=days)) if t.seed_start_time else None


async def publish_episode(session: AsyncSession, episode_id: int) -> dict | None:
    """Send `episode.updated` with the episode as the detail page shows it."""
    from app.events import hub
    ep = await session.get(AnimeEpisode, episode_id)
    if ep is None:
        return None
    await session.refresh(ep)
    data = (await load_seasons(session, [ep.anime_season_id]))[ep.anime_season_id]
    out = episode_json(data, ep, await library_offline(session))
    hub.publish("episode.updated", {"animeId": data.season.anime_id, "seasonId": ep.anime_season_id, "episode": out})
    if ep.id in data.collected:
        from app.api.collections import publish
        await publish(data.collected[ep.id][0])
    return out


async def migration_json(session: AsyncSession) -> dict:
    from app.config import get_settings
    steps = {s.data_migration_source_code: s for s in (await session.scalars(select(DataMigrationStep))).all()}
    legacy = bool(await session.scalar(text(
        "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_name LIKE 'legacy\\_%'")))
    env = get_settings()
    out = []
    for source in ("autoanime", "sonarr"):
        s = steps.get(source)
        out.append({"id": source, "state": s.data_migration_state_code if s else "waiting",
                    "done": s.shows_done if s else 0, "total": s.shows_total if s else 0,
                    "links": s.links_imported if s else 0, "episodes": s.episodes_imported if s else 0,
                    "added": s.shows_added if s else 0, "updated": s.shows_updated if s else 0,
                    **({"url": env.migrate_sonarr_url or None} if source == "sonarr" else {}),
                    "error": {"code": s.error_reason_code, "detail": {"url": env.migrate_sonarr_url, "path": str(env.library_dir)}}
                    if s and s.error_reason_code else None,
                    "nextRetryAt": iso(s.next_retry_time) if s else None})
    finished = all(x["state"] in ("done", "skipped") for x in out)
    started = min((s.created_time for s in steps.values()), default=None)
    ended = max((s.updated_time for s in steps.values()), default=None) if finished and steps else None
    # A failed step only pauses the import until its retry, so the import as a whole is still running.
    return {"state": "done" if finished else "running", "startedAt": iso(started),
            "finishedAt": iso(ended), "legacyTablesKept": legacy, "steps": out}
