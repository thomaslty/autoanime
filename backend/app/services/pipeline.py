"""What happens to an episode's file between the download and the library:

  checking         ffprobe + which subtitles it has (a Traditional track, a Simplified one, the release title, the AI on frames)
  importing        plan none: H.264 8-bit with Traditional subtitles on the picture goes straight in
  waiting_convert  plan transcode / burn_in / convert_burn_in: queued for the one convert slot
  converting       extract → 繁化姬 → encode → verify, then the checks (Traditional, in sync, the picture)
  needs_review     no Chinese subtitles, or a check failed: waits for you (Keep, Retry)
"""
import asyncio
import logging
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AnimeEpisode, AnimeEpisodeEvent, AnimeEpisodeMedia, AnimeEpisodeMediaCheck, AnimeEpisodeMediaSubtitle, AnimeSeason, AnimeSeasonRelease,
    Collection, CollectionFile, Torrent,
)
from app.services import checks, convert, library, llm, media, storage
from app.services.engine import engine

log = logging.getLogger(__name__)

WEEKLY_PRIORITY = 10       # a new weekly episode converts before a collection's backfill
COLLECTION_PRIORITY = 0
PROGRESS_EVERY = 2.0       # seconds between progress events while encoding
BURNS = ("burn_in", "convert_burn_in")


@dataclass
class Choice:
    """The subtitles an episode uses: a track or a file to burn in, or the ones already on the picture."""
    source: str | None = None          # track | file | burned_in; None: no Chinese subtitles found
    language: str | None = None        # zh-Hant | zh-Hans
    track: int | None = None
    file_path: str | None = None
    title: str | None = None
    decided_by: str = "code"
    confidence: float | None = None
    note: str | None = None


def _dec(v: float | None, places: str = "0.01") -> Decimal | None:
    return None if v is None else Decimal(str(v)).quantize(Decimal(places))


async def media_of(session: AsyncSession, episode_id: int) -> AnimeEpisodeMedia | None:
    return await session.scalar(select(AnimeEpisodeMedia).where(AnimeEpisodeMedia.anime_episode_id == episode_id))


async def release_id_of(session: AsyncSession, ep: AnimeEpisode) -> int | None:
    """The release an episode's file comes from: its own, or the collection's that picked it (a collection's release
    feeds many episodes, so it is never an episode's own)."""
    if ep.anime_season_release_id is not None:
        return ep.anime_season_release_id
    return await session.scalar(select(Collection.anime_season_release_id).join(CollectionFile, CollectionFile.collection_id == Collection.id)
                                .where(CollectionFile.anime_episode_id == ep.id))


async def torrent_of(session: AsyncSession, ep: AnimeEpisode) -> Torrent | None:
    release_id = await release_id_of(session, ep)
    if release_id is None:
        return None
    return await session.scalar(select(Torrent).where(Torrent.anime_season_release_id == release_id))


def source_of(t: Torrent) -> Path | None:
    """The episode's video in a weekly torrent: its largest video file."""
    picked = library.pick_video(engine.files(t.id))
    return Path(t.save_path) / picked[0] if picked else None


# --- which subtitles -----------------------------------------------------------------------------------------------

def _tracks(path: Path, probe: media.Probe) -> list[tuple[media.SubtitleTrack, str, int]]:
    """(track, language by the characters of the episode's middle half, line count) of every text subtitle track. Blocking."""
    out = []
    for tr in probe.subtitles:
        if not tr.is_text:
            continue
        lines = media.track_lines(path, tr.index)
        lang = media.language_of_lines(lines, probe.duration)
        log.debug("track #%d %s (%s): %d lines → %s", tr.index, tr.title or "", tr.language or "", len(lines), lang)
        out.append((tr, lang, len(lines)))
    return out


TRADITIONAL_FIRST = ("zh-Hant", "zh-Hans")


async def subtitle_pick(session: AsyncSession, ep: AnimeEpisode) -> str:
    """The episode's own subtitle pick, else its season's: keep, track:zh-Hant or track:zh-Hans."""
    if ep.subtitle_choice_code:
        return ep.subtitle_choice_code
    return await session.scalar(select(AnimeSeason.subtitle_choice_code).where(AnimeSeason.id == ep.anime_season_id))


async def choose_subtitles(session: AsyncSession, source: Path, probe: media.Probe, release_title: str,
                           tracks: list[tuple[media.SubtitleTrack, str, int]], order=TRADITIONAL_FIRST) -> Choice:
    """A track in `order` (Traditional first unless the pick says Simplified) > what the release title promises > the AI on
    3 frames > you."""
    for lang in order:
        found = sorted((t for t in tracks if t[1] == lang), key=lambda t: -t[2])
        if found:
            tr = found[0][0]
            log.info("track #%d is %s", tr.index, "Traditional" if lang == "zh-Hant" else "Simplified")
            return Choice("track", lang, track=tr.index, title=tr.title or tr.language, confidence=0.98)
    hint_source, hint_language = media.title_hint(release_title)
    if hint_source == "burned_in":
        return Choice("burned_in", hint_language, confidence=0.9)
    if not await llm.ai_on(session):
        log.warning("no Chinese subtitle track and nothing in the title; the AI is off, you decide")
        return Choice(decided_by="you", confidence=0)
    at = checks.frame_times(None, probe.duration)
    verdict = await llm.frames_show_subtitles(await asyncio.to_thread(media.frames, source, at))
    if verdict is None:
        return Choice(decided_by="you", confidence=0, note=None)
    if verdict.seen:
        return Choice("burned_in", "zh-Hant" if verdict.traditional else "zh-Hans", decided_by="llm",
                      confidence=verdict.confidence, note=verdict.reason or None)
    return Choice(decided_by="llm", confidence=verdict.confidence, note=verdict.reason or None)


def write_media(m: AnimeEpisodeMedia, source: Path, probe: media.Probe, choice: Choice, keep: bool = False) -> str:
    plan = media.plan_for(probe.video_codec, probe.bit_depth, choice.source, choice.language, keep=keep)
    m.source_path, m.video_codec, m.video_bit_depth, m.audio_codec = str(source), probe.video_codec, probe.bit_depth, probe.audio_codec
    m.subtitle_source_code, m.subtitle_language_code = choice.source, choice.language
    m.subtitle_track_number, m.subtitle_file_path, m.subtitle_title = choice.track, choice.file_path, choice.title
    m.subtitle_decision_maker_code, m.subtitle_confidence, m.subtitle_note = choice.decided_by, _dec(choice.confidence), choice.note
    m.media_plan_code, m.convert_step_code, m.convert_progress, m.output_path = plan, None, Decimal(0), None
    m.error_reason_code = m.error_message = None
    m.kept_as_is = False
    return plan


async def write_tracks(session: AsyncSession, m: AnimeEpisodeMedia, tracks: list[tuple[media.SubtitleTrack, str, int]]) -> None:
    """Every text subtitle track the check read, in place of the last check's."""
    await session.flush()
    await session.execute(delete(AnimeEpisodeMediaSubtitle).where(AnimeEpisodeMediaSubtitle.anime_episode_media_id == m.id))
    for tr, lang, _ in tracks:
        session.add(AnimeEpisodeMediaSubtitle(anime_episode_media_id=m.id, subtitle_track_number=tr.index,
                                              subtitle_language_code=lang, subtitle_title=tr.title or None))


async def check(session: AsyncSession, ep: AnimeEpisode, source: Path, release_title: str,
                choose=None) -> str | None:
    """Probe the file, pick its subtitles and write `anime_episode_media`. Returns the next state, or None when the
    episode moved on (another release, skipped) while this ran. A collection passes its own `choose`; any other episode
    follows its subtitle pick, else its season's."""
    release_id = ep.anime_season_release_id
    m = await media_of(session, ep.id) or AnimeEpisodeMedia(anime_episode_id=ep.id)
    tracks, keep = [], False
    try:
        probe = await asyncio.to_thread(media.probe, source)
    except media.MediaError as e:
        if share := await storage.unreachable("downloads"):
            raise share from e  # the file is fine, the share is away: the check waits for it
        log.warning("ep %s: %s unreadable: %s", ep.id, source.name, e.message)
        probe, choice = None, None
        error = e
    else:
        if choose:
            choice = await choose(probe)
        else:
            pick = await subtitle_pick(session, ep)
            keep = pick == "keep"
            tracks = await asyncio.to_thread(_tracks, source, probe)
            order = ("zh-Hans", "zh-Hant") if pick == "track:zh-Hans" else TRADITIONAL_FIRST
            choice = await choose_subtitles(session, source, probe, release_title, tracks, order)
        error = None
    await session.refresh(ep)
    if ep.anime_season_release_id != release_id or ep.anime_episode_state_code != "checking":
        return None
    if error:
        m.source_path, m.video_codec, m.video_bit_depth, m.media_plan_code = str(source), "", 0, "hold"
        m.error_reason_code, m.error_message = error.code, error.message
        plan = None
    else:
        plan = write_media(m, source, probe, choice, keep=keep)
        log.info("ep %s: %s %s-bit, subtitles %s %s%s → %s", ep.id, probe.video_codec, probe.bit_depth, choice.source,
                 choice.language, " (keep)" if keep else "", plan)
    session.add(m)
    if not choose and not error:
        await write_tracks(session, m, tracks)
    ep.anime_episode_state_code = ("failed" if plan is None else "importing" if plan == "none"
                                   else "needs_review" if plan == "hold" else "waiting_convert")
    await session.commit()
    return ep.anime_episode_state_code


# --- the convert ---------------------------------------------------------------------------------------------------

def subtitle_input(m: AnimeEpisodeMedia) -> convert.SubtitleInput:
    return convert.SubtitleInput(m.subtitle_language_code, track_index=m.subtitle_track_number,
                                 file_path=Path(m.subtitle_file_path) if m.subtitle_file_path else None)


async def run_convert(session: AsyncSession, ep: AnimeEpisode, m: AnimeEpisodeMedia, publish) -> list[checks.Check] | None:
    """extract → 繁化姬 → encode → verify → checks. Progress goes to the row and `publish()` every 2 s.
    Returns the checks, or None when the episode moved on while it ran (the half-made file is removed).
    Raises zhconvert.ZhconvertError (try again later) and convert.ConvertError (failed)."""
    release_id = ep.anime_season_release_id
    work = convert.work_dir(f"ep-{ep.id}")
    dest = work / f"ep-{ep.id}.mp4"
    source = Path(m.source_path)
    probe = await asyncio.to_thread(media.probe, source)

    async def step(code: str) -> None:
        m.convert_step_code = code
        await session.commit()
        await publish()

    async def moved_on() -> bool:
        await session.refresh(ep)
        return ep.anime_season_release_id != release_id or ep.anime_episode_state_code != "converting"

    lines = None
    ass = None
    if m.media_plan_code in BURNS:
        ass = await convert.prepare_subtitle(source, subtitle_input(m), work, step)
        lines = media.read_subtitle_file(ass)
    await step("encode")
    shared = {"progress": 0.0, "fps": None, "stop": False}

    def on_progress(p: float, fps: float | None) -> None:
        shared["progress"], shared["fps"] = p, fps

    started = time.monotonic()
    job = asyncio.create_task(asyncio.to_thread(convert.encode, source, dest, ass, duration=probe.duration,
                                                audio_codec=probe.audio_codec, on_progress=on_progress,
                                                should_stop=lambda: shared["stop"]))
    try:
        while not job.done():
            await asyncio.wait({job}, timeout=PROGRESS_EVERY)
            if job.done():
                break
            if await moved_on():
                shared["stop"] = True
                continue
            p = shared["progress"]
            elapsed = time.monotonic() - started
            convert.live[ep.id] = {"fps": round(shared["fps"]) if shared["fps"] else None,
                                   "etaSeconds": round(elapsed / p * (1 - p)) if p > 0.01 else None}
            m.convert_progress = _dec(min(p, 0.9999), "0.0001")
            await session.commit()
            await publish()
        await job
    except convert.ConvertCancelled:
        convert.cleanup(work)
        return None
    finally:
        convert.live.pop(ep.id, None)
    await step("verify")
    await asyncio.to_thread(convert.verify, dest, probe.duration)
    if await moved_on():
        convert.cleanup(work)
        return None
    m.output_path, m.convert_progress = str(dest), Decimal(1)
    await session.commit()
    return await run_checks(session, dest, m, lines, probe.duration)


async def run_checks(session: AsyncSession, video: Path, m: AnimeEpisodeMedia, lines: list[media.Line] | None,
                     duration: float | None) -> list[checks.Check]:
    if m.media_plan_code in BURNS:
        sync, loud = await checks.in_sync(video, lines or [])
        found = [checks.traditional(lines or [], duration), sync]
        if sync.passed is False and loud:
            from app.services import collections
            await collections.measure_others(session, m.anime_episode_id, loud)
    else:
        found = [checks.skipped("traditional", "rename"), checks.skipped("sync", "rename")]
    found.append(await checks.picture(video, lines, duration, ai=await llm.ai_on(session)))
    await save_checks(session, m, found)
    return found


async def save_checks(session: AsyncSession, m: AnimeEpisodeMedia, found: list[checks.Check]) -> None:
    await session.execute(delete(AnimeEpisodeMediaCheck).where(AnimeEpisodeMediaCheck.anime_episode_media_id == m.id))
    for c in found:
        session.add(AnimeEpisodeMediaCheck(
            anime_episode_media_id=m.id, media_check_type_code=c.type, passed=c.passed, media_check_skip_reason_code=c.skip_reason,
            decision_maker_code=c.decision_maker, confidence=_dec(c.confidence),
            sync_offset_seconds=_dec(c.offset), sync_match=_dec(c.match, "0.001"), note=c.note))
    await session.flush()


def failed_message(e: Exception) -> str:
    return getattr(e, "message", None) or str(e) or type(e).__name__


# --- your decisions ------------------------------------------------------------------------------------------------

async def keep(session: AsyncSession, ep: AnimeEpisode) -> bool:
    """Into the library as it is: the converted file when there is one, else the download. False when nothing waits."""
    m = await media_of(session, ep.id)
    if ep.anime_episode_state_code != "needs_review" or m is None:
        return False
    m.kept_as_is = True
    release_id = await release_id_of(session, ep)
    release = await session.get(AnimeSeasonRelease, release_id) if release_id else None
    session.add(AnimeEpisodeEvent(anime_episode_id=ep.id, anime_episode_event_type_code="kept_as_is",
                                  description=release.title if release else m.source_path))
    ep.anime_episode_state_code = "importing"
    await session.commit()
    return True


async def retry(session: AsyncSession, ep: AnimeEpisode) -> str | None:
    """Check again (nothing was found, or the file did not read), or convert again from the start.
    Returns the job to queue: check_media | convert_episode, or None when nothing waits."""
    if ep.anime_episode_state_code not in ("failed", "needs_review", "waiting_convert"):
        return None
    m = await media_of(session, ep.id)
    if m is None and ep.anime_episode_state_code == "failed":
        return None  # a download that failed: Download again restarts it
    if m is None or m.media_plan_code == "hold" or m.error_reason_code in ("media_unreadable", "download_damaged"):
        if m is not None and m.error_reason_code == "download_damaged":
            m.error_reason_code = m.error_message = None  # Retry downloads the damaged pieces once more
        ep.anime_episode_state_code = "checking"
        await session.commit()
        return "check_media"
    m.error_reason_code = m.error_message = None
    m.convert_step_code, m.convert_progress, m.kept_as_is = None, Decimal(0), False
    ep.anime_episode_state_code = "waiting_convert"
    await session.commit()
    return "convert_episode"

