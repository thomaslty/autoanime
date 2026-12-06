"""Backfill: a finished season from one dmhy link, magnet, .torrent or a pack an RSS link found.

  add      the link → its title, hash and file list; the show (a TMDB or Bangumi id, or the pack's season) and season;
           an `anime_season_release` (source collection) and a `collection` row, reading
  read     the `read_collection` job: peers (the metadata) → probe (the start and 16 MB from the middle of every episode
           file, subtitle archives whole) → ai (which files are episodes, the season) → each file's subtitle options and
           a suggestion
  start    only the picked files (and the subtitle archive they use) download; each finished file goes through
           check_media → convert → checks → import like a weekly episode
"""
import asyncio
import logging
import re
import shutil
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    Anime,
    AnimeAlias,
    AnimeEpisode,
    AnimeEpisodeEvent,
    AnimeSeason,
    AnimeSeasonRelease,
    Collection,
    CollectionFile,
    CollectionFileSubtitle,
    Torrent,
)
from app.services import catalog, dmhy, llm, media, names, schedule, subgroups, titles, tmdb, tvdb
from app.services.engine import AddRequest, engine

log = logging.getLogger("app.collection")

HEADER_BYTES = 4 * 1024 * 1024    # the start of an episode file: its track list (and an mp4's index when it sits in front)
MIDDLE_BYTES = 16 * 1024 * 1024   # and this much from its middle, where the language is judged: a group can sing the
                                  # opening in Simplified and subtitle the episode itself in Traditional
NO_PEERS_AFTER = 120          # seconds without metadata before the page says no peers (it keeps waiting)
READ_FOR = 20 * 60            # seconds one read job waits before it hands its slot back and comes again
VIDEO = {".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".webm", ".mov", ".wmv", ".flv", ".rmvb"}
SUBS = {".ass", ".ssa", ".srt"}
ARCHIVES = {".zip", ".7z", ".rar"}
FONTS = {".ttf", ".otf", ".ttc", ".woff", ".woff2"}
AUDIO = {".flac", ".mp3", ".m4a", ".wav", ".aac", ".ogg", ".opus", ".ape", ".tak", ".mka"}
IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".jxl", ".bmp", ".gif", ".tif", ".tiff", ".avif"}
EXTRA = re.compile(r"(?<![A-Za-z])(NC ?OP|NC ?ED|OP\d*|ED\d*|Menu|PV|CM|Preview|Trailer|Teaser|Bonus|Extras?|SPs?|"
                   r"Special|Making|特典|映像特典|預告|预告)(?![A-Za-z])", re.I)
FONT_WORDS = re.compile(r"font|字体|字體|字型", re.I)
SUB_WORDS = re.compile(r"sub|字幕|\bass\b|\bsrt\b|\bsc\b|\btc\b|chs|cht", re.I)


class CollectionError(Exception):
    def __init__(self, code: str, status: int = 400, **detail):
        super().__init__(code)
        self.code, self.status, self.detail = code, status, detail


def now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)


def _dec(v: float | None) -> Decimal | None:
    return None if v is None else Decimal(str(round(v, 2)))


def work_dir(collection_id: int) -> Path:
    return get_settings().downloads_dir / ".autoanime" / f"collection-{collection_id}"


# --- what a file is ------------------------------------------------------------------------------------------------

def role_of(path: str, size: int) -> str:
    p = Path(path)
    ext = p.suffix.lower()
    if ext in VIDEO:
        return "extra" if EXTRA.search(p.stem) or any(EXTRA.fullmatch(part) for part in p.parts[:-1]) else "episode"
    if ext in SUBS:
        return "subtitles"
    if ext in FONTS:
        return "fonts"
    if ext in ARCHIVES:
        if FONT_WORDS.search(p.name):
            return "fonts"
        return "subtitles" if SUB_WORDS.search(p.name) or size < 50 * 1024 * 1024 else "other"
    if ext in AUDIO:
        return "music"
    if ext in IMAGES or ext == ".pdf":
        return "book"
    return "other"


_EPISODE = [re.compile(r"S\d{1,2}E(\d{1,4})", re.I), re.compile(r"\bE[Pp]?(\d{1,4})\b"), re.compile(r"第(\d{1,4})[話话集]"),
            re.compile(r"\[(\d{1,4})(?:v\d)?\]"), re.compile(r" - (\d{1,4})(?:v\d)?(?: |\[|\.|$)"), re.compile(r"(?<![\d.])(\d{1,3})(?![\d.]|p\b|bit)")]


def episode_number_of(name: str) -> int | None:
    stem = Path(name).stem
    p = titles.parse(stem)
    if p.episode and not p.is_pack:
        return p.episode
    for rx in _EPISODE:
        m = rx.search(stem)
        if m and 0 < int(m.group(1)) < 2000:
            return int(m.group(1))
    return None


def parts_of_episode(size: int) -> list[tuple[int, int]]:
    """The byte ranges a read takes of one episode file: its start, and MIDDLE_BYTES around its middle."""
    start = max(0, size // 2 - MIDDLE_BYTES // 2)
    return [(0, min(size, HEADER_BYTES)), (start, min(size, start + MIDDLE_BYTES))]


def read_plan(files: list[tuple[int, str, int]]) -> tuple[dict[int, list[tuple[int, int]]], list[int]]:
    """Read only this much: the start and the middle of each episode file, subtitle archives and loose subtitle files whole."""
    parts = {i: parts_of_episode(size) for i, path, size in files if role_of(path, size) == "episode"}
    whole = [i for i, path, size in files if role_of(path, size) == "subtitles"]
    return parts, whole


# --- add -----------------------------------------------------------------------------------------------------------

@dataclass
class Source:
    title: str
    info_hash: str
    magnet: str | None = None
    torrent_file: bytes | None = None
    page_url: str | None = None
    size: int | None = None
    files: list[tuple[str, int]] | None = None


async def source_of(url: str | None, torrent_file: bytes | None) -> Source:
    """What the pasted link or the uploaded .torrent is."""
    import libtorrent as lt
    if torrent_file is not None:
        try:
            ti = lt.torrent_info(lt.bdecode(torrent_file))
        except Exception:
            raise CollectionError("invalid_torrent")
        fs = ti.files()
        return Source(title=ti.name(), info_hash=str(ti.info_hashes().v1), torrent_file=torrent_file, size=ti.total_size(),
                      files=[(fs.file_path(i), fs.file_size(i)) for i in range(fs.num_files())])
    url = (url or "").strip()
    if url.startswith("magnet:?"):
        info_hash = dmhy.info_hash_of(url)
        try:
            lt.parse_magnet_uri(url)
        except Exception:
            info_hash = None
        if not info_hash:
            raise CollectionError("invalid_collection_link")
        import urllib.parse
        dn = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("dn", [""])[0]
        return Source(title=dn or f"magnet {info_hash[:8]}…", info_hash=info_hash, magnet=url)
    if dmhy.is_topic(url):
        try:
            topic = await dmhy.fetch_topic(url)
        except dmhy.FeedError as e:
            raise CollectionError(e.code, 502 if e.code == "dmhy_unreachable" else 400)
        return Source(title=topic.title, info_hash=topic.info_hash, magnet=topic.magnet, page_url=url,
                      size=sum(s for _, s in topic.files) or None, files=topic.files)
    raise CollectionError("invalid_collection_link")


async def _series(tvdb_id: int | None) -> tvdb.TvdbSeries | None:
    if not tvdb_id:
        return None
    try:
        return await tvdb.series(tvdb_id)
    except tvdb.TvdbError:
        raise CollectionError("tvdb_unreachable", 502)


async def _show(session: AsyncSession, tmdb_id: int | None, bangumi_id: int | None) -> tuple[Anime, tvdb.TvdbSeries | None]:
    """The show to backfill: tracked already, or added now (like Track, in manual mode)."""
    if tmdb_id is None and bangumi_id is not None:
        season = await session.scalar(select(AnimeSeason).where(AnimeSeason.bangumi_subject_id == bangumi_id))
        if season is not None:
            tmdb_id = (await session.get(Anime, season.anime_id)).tmdb_id
        else:
            subject = await schedule.show(session, bangumi_id)
            for query in ([subject.name_ja, subject.name_zh] if subject else []):
                try:
                    hits = await tmdb.search(query) if query else []
                except tmdb.TmdbError:
                    raise CollectionError("tmdb_unreachable", 502)
                if hits:
                    tmdb_id = hits[0].tmdb_id
                    break
    if tmdb_id is None:
        raise CollectionError("collection_unreadable")
    anime = await session.scalar(select(Anime).where(Anime.tmdb_id == tmdb_id))
    if anime is not None:
        return anime, await _series(anime.tvdb_id)
    try:
        show = await tmdb.details(tmdb_id)
    except tmdb.TmdbError:
        raise CollectionError("tmdb_unreachable", 502)
    series = await _series(show.tvdb_id)
    anime = await catalog.ensure_anime(
        session, tmdb_id=show.tmdb_id, tvdb_id=show.tvdb_id, name_zh=show.name_zh, name_original=show.name_original,
        name_en=(series.name_en if series else None) or show.name_en, year=(series.year if series else None) or show.first_air_year,
        overview=show.overview, poster_url=show.poster_url, status=series.status if series else "ended",
        other_names=(series.aliases if series else []) + show.alt_titles)
    await catalog.refresh_anime(session, anime, show, series)
    return anime, series


async def show_names(session: AsyncSession, anime: Anime) -> list[str]:
    aliases = (await session.scalars(select(AnimeAlias.name).where(AnimeAlias.anime_id == anime.id))).all()
    return [n for n in [anime.name_zh, anime.name_original, anime.name_en, *aliases] if n]


def names_in(title: str, show: list[str]) -> bool:
    t = names.normalize(names.to_taiwan(title))
    for n in show:
        k = names.normalize(names.to_taiwan(n))
        if len(k) >= 2 and k in t:
            return True
    return False


def season_fit(title: str, top_episode: int | None, counts: dict[int, int]) -> tuple[int, float, str | None]:
    """(season, confidence, note): the title's season marker, else the latest season with that many episodes."""
    marker = titles.season_of(title) or titles.parse(title).season
    if marker and (not counts or marker in counts):
        return marker, 0.95, None
    rng = titles.parse(title).episode_range
    top = (rng[1] if rng else None) or top_episode or 1
    fits = sorted(n for n, c in counts.items() if n > 0 and c >= top)
    if not fits:
        return (max(counts) if counts else 1), 0.5, f"no season has {top} episodes"
    return fits[-1], 0.9 if len(fits) == 1 else 0.6, None


async def _season(session: AsyncSession, anime: Anime, number: int, series: tvdb.TvdbSeries | None,
                   bangumi_id: int | None = None) -> AnimeSeason:
    season = await session.scalar(select(AnimeSeason).where(AnimeSeason.anime_id == anime.id, AnimeSeason.season_number == number))
    if season is None:
        season = await catalog.ensure_season(session, anime, number, series.season(number) if series else [], mode="manual",
                                             bangumi_id=bangumi_id)
    return season


async def add(session: AsyncSession, *, url: str | None = None, release_id: int | None = None, torrent_file: bytes | None = None,
              tmdb_id: int | None = None, bangumi_id: int | None = None) -> Collection:
    """The Backfill dialog's Read. Raises CollectionError with the code the dialog shows."""
    if release_id is not None:
        release = await session.get(AnimeSeasonRelease, release_id)
        if release is None:
            raise CollectionError("not_found", 404)
        src = Source(title=release.title, info_hash=release.info_hash, magnet=release.magnet_uri, torrent_file=release.torrent_file)
    else:
        src = await source_of(url, torrent_file)
        release = None
    existing = await session.scalar(select(Collection).join(AnimeSeasonRelease, Collection.anime_season_release_id == AnimeSeasonRelease.id)
                                    .where(AnimeSeasonRelease.info_hash == src.info_hash))
    if existing is not None:
        raise CollectionError("collection_exists", 409, id=existing.id)
    if release is not None:
        season = await session.get(AnimeSeason, release.anime_season_id)
        maker, confidence, note = "code", 1.0, None
    else:
        anime, series = await _show(session, tmdb_id, bangumi_id)
        show = await show_names(session, anime)
        if not names_in(src.title, show) and await llm.ai_on(session):
            verdict = await llm.same_show(name_zh=anime.name_zh, name_ja=anime.name_original, name_en=anime.name_en, season=1,
                                          premiere=None, aliases=show[3:], sample_titles=[src.title])
            if verdict is not None and not verdict.same and verdict.confidence >= 0.7:
                raise CollectionError("collection_other_show", name=anime.name_zh)
        counts = {n: len(series.season(n)) for n in series.season_numbers} if series else {}
        top = max((episode_number_of(p) or 0 for p, _ in (src.files or []) if role_of(p, 0) == "episode"), default=0) or None
        number, confidence, note = season_fit(src.title, top, counts)
        maker = "code"
        season = await _season(session, anime, number, series, bangumi_id)
        release = await session.scalar(select(AnimeSeasonRelease).where(
            AnimeSeasonRelease.anime_season_id == season.id, AnimeSeasonRelease.info_hash == src.info_hash))
        if release is None:
            groups = await subgroups.ordered(session)
            g = subgroups.find(groups, src.title)
            release = AnimeSeasonRelease(anime_season_id=season.id, release_source_code="collection", title=src.title,
                                         info_hash=src.info_hash, magnet_uri=src.magnet, torrent_file=src.torrent_file,
                                         size_bytes=src.size, subgroup_id=g.id if g else None, published_time=now())
            session.add(release)
            await session.flush()
    c = Collection(anime_season_release_id=release.id, dmhy_page_url=src.page_url, collection_state_code="reading",
                   collection_step_code="peers", season_decision_maker_code=maker, season_confidence=_dec(confidence),
                   season_note=note)
    session.add(c)
    await session.flush()
    log.info("collection %s: added %s (season %s)", c.id, src.title, season.season_number)
    return c


# --- read ----------------------------------------------------------------------------------------------------------

async def torrent_of(session: AsyncSession, c: Collection) -> Torrent | None:
    return await session.scalar(select(Torrent).where(Torrent.anime_season_release_id == c.anime_season_release_id))


async def ensure_torrent(session: AsyncSession, c: Collection) -> Torrent:
    """The collection's torrent, in the engine; while it is read only the parts it reads come (read_plan)."""
    release = await session.get(AnimeSeasonRelease, c.anime_season_release_id)
    t = await torrent_of(session, c)
    if t is None:
        t = Torrent(anime_season_release_id=release.id, torrent_state_code="metadata", save_path=str(get_settings().downloads_dir))
        session.add(t)
        await session.flush()
        await session.commit()
    if engine.running and not engine.has(t.id):
        reading = c.collection_state_code == "reading"
        engine.add(AddRequest(torrent_id=t.id, save_path=t.save_path, magnet=release.magnet_uri, torrent_file=release.torrent_file,
                              fastresume=t.fastresume, parts_of=read_plan if reading else None))
    return t


@dataclass
class Option:
    source: str
    language: str | None
    track: int | None = None
    from_file: int | None = None        # collection_file id of the archive or loose file
    path_in_archive: str | None = None
    title: str | None = None
    format: str | None = None
    sample: str | None = None


def _sample_lines(path: Path, index: int) -> list[media.Line]:
    """A track's lines from a file with only some parts on disk: what ffmpeg read around the gaps is kept, at the
    episode's own times (-copyts: when fonts fill the start, the first packet sits in the middle part)."""
    r = media._run(["ffmpeg", "-v", "quiet", "-copyts", "-i", str(path), "-map", f"0:{index}", "-c:s", "ass", "-f", "ass", "pipe:1"], binary=True)
    return media.parse_ass(media.decode(r.stdout or b""))


def _copy_parts(source: Path, dest: Path, parts: list[tuple[int, int]]) -> Path:
    """The parts a read downloaded, each at its own place in a copy with gaps (taking no disk) that ends where the last
    part ends: ffmpeg reads the track list at the start and finds the middle after the gap."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(source, "rb") as fin, open(dest, "wb") as fout:
        for a, b in parts:
            fin.seek(a)
            fout.seek(a)
            fout.write(fin.read(b - a))
    return dest


def _language_of_file(path: Path, lines: list[media.Line]) -> str:
    lang = media.language_of_lines(lines)
    if lang != "other":
        return lang
    n = path.name.lower()
    if re.search(r"\.(tc|cht|big5)\.|繁", n):
        return "zh-Hant"
    if re.search(r"\.(sc|chs|gb)\.|简|簡", n):
        return "zh-Hans"
    return "other"


def probe_files(c_id: int, save_path: Path, files: list[CollectionFile]) -> dict[int, dict]:
    """Blocking. Per episode file: {probe, tracks: [Option]}; plus 'subs': [(file id, episode number, Option)] read from
    the archives and loose subtitle files."""
    work = work_dir(c_id)
    out: dict = {"subs": []}
    for f in files:
        if f.collection_file_role_code == "episode":
            try:
                parts = parts_of_episode(f.size_bytes)
                sample = _copy_parts(save_path / f.path, work / "samples" / f"{f.file_index}{Path(f.path).suffix}", parts)
                p = media.probe(sample)
            except (OSError, media.MediaError) as e:
                log.warning("collection %s: %s unreadable: %s", c_id, f.path, getattr(e, "message", e))
                out[f.id] = {"probe": None, "tracks": [], "sample": None}
                continue
            tracks = []
            for tr in p.subtitles:
                if not tr.is_text:
                    continue
                lines = media.middle(_sample_lines(sample, tr.index), p.duration)
                lang = media.language_of(" ".join(l.text for l in lines))
                log.debug("collection %s: %s track #%d %s: %d lines in the middle → %s", c_id, Path(f.path).name, tr.index,
                          tr.title or "", len(lines), lang)
                tracks.append(Option("track", lang, track=tr.index, title=tr.title or tr.language, format=tr.codec,
                                     sample=media.sample_line(lines)))
            out[f.id] = {"probe": p, "tracks": tracks, "sample": sample, "middle_from": parts[-1][0]}
        elif f.collection_file_role_code == "subtitles":
            src = save_path / f.path
            if Path(f.path).suffix.lower() in ARCHIVES:
                dest = work / "subs" / str(f.file_index)
                try:
                    inside = media.extract_archive(src, dest)
                except Exception as e:  # a broken archive, or one over the cap, gives no options
                    log.warning("collection %s: %s: %s", c_id, f.path, e)
                    continue
                entries = [(p, str(p.relative_to(dest))) for p in inside if p.suffix.lower() in SUBS]
            else:
                entries = [(src, None)]
            for path, inner in entries:
                try:
                    lines = media.read_subtitle_file(path)
                except Exception as e:
                    log.warning("collection %s: skipped subtitles %s, they do not read: %s: %s", c_id, path.name, type(e).__name__, e)
                    continue
                number = episode_number_of(path.name)
                label = f"{Path(f.path).name} → {path.name}" if inner else path.name
                out["subs"].append((f.id, number, Option("file", _language_of_file(path, lines), from_file=f.id, path_in_archive=inner,
                                                         title=label, format=path.suffix.lstrip(".").lower(),
                                                         sample=media.sample_line(lines))))
    fill_from_other_episodes(out)
    return out


def fill_from_other_episodes(found: dict) -> None:
    """A track whose middle part holds too few lines to tell its language takes the language of the same track (number
    and title) in another episode of the pack, where its middle had enough lines: a pack keeps one track layout."""
    tracks = [o for key, info in found.items() if key != "subs" for o in info["tracks"]]
    seen: dict[tuple, Counter] = {}
    for o in tracks:
        if o.language in ("zh-Hant", "zh-Hans"):
            seen.setdefault((o.track, o.title), Counter())[o.language] += 1
    for o in tracks:
        if o.language == "other" and (o.track, o.title) in seen:
            o.language = seen[(o.track, o.title)].most_common(1)[0][0]


RANK = [("track", "zh-Hant"), ("file", "zh-Hant"), ("track", "zh-Hans"), ("file", "zh-Hans")]


async def read(session: AsyncSession, c: Collection, publish=None) -> str:
    """One run of the read job. Returns 'waiting' (come again later), 'ready' or 'failed'."""
    async def say():
        await session.commit()
        if publish:
            await publish(c.id)

    await session.refresh(c, ["files"])
    t = await ensure_torrent(session, c)
    started = asyncio.get_running_loop().time()
    while not engine.has_metadata(t.id):
        waited = asyncio.get_running_loop().time() - started
        if waited > NO_PEERS_AFTER and c.error_reason_code != "no_peers":
            c.error_reason_code = "no_peers"
            log.warning("collection %s: no peers after %d s, still waiting", c.id, NO_PEERS_AFTER)
            await say()
        if waited > READ_FOR:
            return "waiting"
        await asyncio.sleep(1)
    if c.error_reason_code == "no_peers":
        c.error_reason_code = None
    listed = engine.file_list(t.id)
    if not c.files:
        for i, path, size in listed:
            role = role_of(path, size)
            ep = episode_number_of(path) if role == "episode" else None
            session.add(CollectionFile(collection_id=c.id, file_index=i, path=path, size_bytes=size, collection_file_role_code=role,
                                       episode_number=ep, episode_decision_maker_code="code" if role == "episode" else None,
                                       episode_confidence=_dec(0.9 if ep else 0.3) if role == "episode" else None,
                                       collection_file_state_code="planned" if role == "episode" else "skipped"))
        c.collection_step_code = "probe"
        await session.flush()
        await session.refresh(c, ["files"])
        log.info("collection %s: read: %d files, %d episodes", c.id, len(listed), sum(f.collection_file_role_code == "episode" for f in c.files))
        await say()
    parts, whole = read_plan(listed)
    pieces = engine.fetch_parts(t.id, parts, whole)
    while not engine.have_pieces(t.id, pieces):
        if asyncio.get_running_loop().time() - started > READ_FOR:
            return "waiting"
        await asyncio.sleep(1)
    found = await asyncio.to_thread(probe_files, c.id, Path(t.save_path), list(c.files))
    c.collection_step_code = "ai"
    await say()
    await _decide(session, c, found)
    c.collection_state_code, c.collection_step_code = "ready", None
    await say()
    return "ready"


async def _decide(session: AsyncSession, c: Collection, found: dict) -> None:
    """Which files are which episode (the AI, else the numbers in the names), the options and a suggestion per file."""
    release = await session.get(AnimeSeasonRelease, c.anime_season_release_id)
    season = await session.get(AnimeSeason, release.anime_season_id)
    anime = await session.get(Anime, season.anime_id)
    ai = await llm.ai_on(session)
    files = list(c.files)
    if ai:
        try:
            series = await tvdb.series(anime.tvdb_id) if anime.tvdb_id else None
        except tvdb.TvdbError as e:
            log.warning("collection %s: TheTVDB did not answer, the AI decides without its season list: %s", c.id, e.code)
            series = None
        seasons = [(n, len(series.season(n)), str(min((e.air_date for e in series.season(n) if e.air_date), default="") or None))
                   for n in series.season_numbers] if series else []
        verdict = await llm.read_folders(title=release.title, show=f"{anime.name_zh} / {anime.name_original}", seasons=seasons,
                                         files=[(f.file_index, f.path, f.size_bytes) for f in files])
        if verdict is not None:
            c.folders_decision_maker_code, c.folders_confidence, c.folders_note = "llm", _dec(verdict.folders_confidence), verdict.folders_note or None
            for f in files:
                if f.file_index not in verdict.episodes or f.collection_file_role_code not in ("episode", "extra"):
                    continue
                number = verdict.episodes[f.file_index]
                f.collection_file_role_code = "episode" if number else "extra"
                f.episode_number = number
                f.episode_decision_maker_code, f.episode_confidence = ("llm", _dec(verdict.folders_confidence)) if number else (None, None)
                f.collection_file_state_code = "planned" if number else "skipped"
            if verdict.season and verdict.season != season.season_number and verdict.season_confidence >= 0.7 and series \
                    and verdict.season in series.season_numbers:
                moved = await _season(session, anime, verdict.season, series)
                release.anime_season_id = moved.id
                c.season_decision_maker_code, c.season_confidence, c.season_note = "llm", _dec(verdict.season_confidence), verdict.season_note or None
            elif verdict.season == season.season_number:
                c.season_decision_maker_code, c.season_confidence = "llm", _dec(max(verdict.season_confidence, float(c.season_confidence)))
                c.season_note = verdict.season_note or c.season_note
    if c.folders_decision_maker_code is None:
        c.folders_decision_maker_code, c.folders_confidence = "code", _dec(0.9 if all(f.episode_number for f in files
                                                                                  if f.collection_file_role_code == "episode") else 0.5)
    hint_source, hint_language = media.title_hint(release.title)
    picture_verdict = None
    episodes = [f for f in files if f.collection_file_role_code == "episode"]
    for f in episodes:
        info = found.get(f.id) or {"probe": None, "tracks": []}
        p = info["probe"]
        if p is not None:
            f.video_codec, f.video_bit_depth, f.audio_codec = p.video_codec, p.bit_depth, p.audio_codec
        # a track or file whose text is neither Traditional nor Simplified (signs only, another language) is no choice
        options = [o for o in info["tracks"] if o.language in ("zh-Hant", "zh-Hans")] + \
            [o for fid, number, o in found["subs"] if o.language in ("zh-Hant", "zh-Hans") and
             (number == f.episode_number or (number is None and len(episodes) == 1))]
        options.append(Option("burned_in", hint_language if hint_source == "burned_in" else None))
        rows = []
        for o in options:
            row = CollectionFileSubtitle(collection_file_id=f.id, subtitle_source_code=o.source, subtitle_language_code=o.language
                                         if o.language in ("zh-Hant", "zh-Hans", "other") else None, track_number=o.track,
                                         source_collection_file_id=o.from_file, path_in_archive=o.path_in_archive, title=o.title,
                                         format=o.format, sample_line=o.sample)
            session.add(row)
            rows.append(row)
        await session.flush()
        best = next((r for want in RANK for r in rows if (r.subtitle_source_code, r.subtitle_language_code) == want), None)
        if best is not None:
            f.suggested_collection_file_subtitle_id = best.id
            f.suggestion_decision_maker_code, f.suggestion_confidence = "code", _dec(0.97)
            continue
        picture = rows[-1]
        f.suggested_collection_file_subtitle_id = picture.id
        if ai and info.get("sample") is not None and picture_verdict is None:
            # only the start and the middle of the file are on disk: the frames come from the middle part
            at = await asyncio.to_thread(media.frame_times_after, info["sample"], info["middle_from"])
            jpegs = await asyncio.to_thread(media.frames, info["sample"], at, real_times=True) if at else []
            if jpegs:   # no frame read: the next file's middle is tried
                picture_verdict = await llm.frames_show_subtitles(jpegs) or False
        if picture_verdict and picture_verdict.seen:
            # the AI saw subtitles on the picture: Traditional ones go straight in, Simplified ones wait for you
            picture.subtitle_language_code = "zh-Hant" if picture_verdict.traditional else "zh-Hans"
            f.suggestion_decision_maker_code = "llm" if picture_verdict.traditional else "you"
            f.suggestion_confidence, f.suggestion_note = _dec(picture_verdict.confidence), picture_verdict.reason or None
        elif picture_verdict:
            f.suggestion_decision_maker_code, f.suggestion_confidence = "you", _dec(picture_verdict.confidence)
            f.suggestion_note = picture_verdict.reason or None
        else:
            f.suggestion_decision_maker_code, f.suggestion_confidence = "you", _dec(0.8 if hint_source == "burned_in" else 0)
    await session.flush()


# --- which subtitle a file uses ------------------------------------------------------------------------------------

def picked_option(c: Collection, f: CollectionFile) -> tuple[CollectionFileSubtitle | None, str, bool]:
    """(the option, who decided, confirmed): yours, else the quick setting's kind, else the suggestion."""
    by_id = {o.id: o for o in f.subtitles}
    if f.chosen_collection_file_subtitle_id in by_id:
        return by_id[f.chosen_collection_file_subtitle_id], "you", True
    if c.quick_subtitle_source_code:
        o = next((o for o in f.subtitles if o.subtitle_source_code == c.quick_subtitle_source_code and
                  (c.quick_subtitle_source_code == "burned_in" or o.subtitle_language_code == c.quick_subtitle_language_code)), None)
        return o, "you", o is not None
    o = by_id.get(f.suggested_collection_file_subtitle_id)
    maker = f.suggestion_decision_maker_code or "code"
    return o, maker, o is not None and maker != "you"


def option_path(c: Collection, o: CollectionFileSubtitle, files: dict[int, CollectionFile], save_path: Path) -> Path | None:
    if o.subtitle_source_code != "file" or o.source_collection_file_id not in files:
        return None
    src = files[o.source_collection_file_id]
    if o.path_in_archive:
        return work_dir(c.id) / "subs" / str(src.file_index) / o.path_in_archive
    return save_path / src.path


async def file_of_episode(session: AsyncSession, episode_id: int) -> CollectionFile | None:
    return await session.scalar(select(CollectionFile).where(CollectionFile.anime_episode_id == episode_id))


async def source_for(session: AsyncSession, ep: AnimeEpisode):
    """For check_media: (torrent, the file, the release title, choose(probe) → Choice), or None for a weekly episode."""
    from app.services.pipeline import Choice
    f = await file_of_episode(session, ep.id)
    if f is None:
        return None
    c = await session.get(Collection, f.collection_id)
    await session.refresh(c, ["files"])
    await session.refresh(f, ["subtitles"])
    t = await torrent_of(session, c)
    release = await session.get(AnimeSeasonRelease, c.anime_season_release_id)
    save_path = Path(t.save_path)
    o, maker, _ = picked_option(c, f)
    files = {x.id: x for x in c.files}

    async def choose(probe) -> Choice:
        if o is None:
            return Choice(decided_by="you", confidence=0)
        confidence = 1.0 if maker == "you" else float(f.suggestion_confidence or 0)
        if o.subtitle_source_code == "burned_in":
            # saying "already on the picture" yourself says the Traditional subtitles are there
            return Choice("burned_in", "zh-Hant" if maker == "you" else o.subtitle_language_code, decided_by=maker,
                          confidence=confidence, note=f.suggestion_note)
        path = option_path(c, o, files, save_path)
        return Choice(o.subtitle_source_code, o.subtitle_language_code, track=o.track_number, file_path=str(path) if path else None,
                      title=o.title, decided_by=maker, confidence=confidence, note=f.suggestion_note)

    return t, save_path / f.path, release.title, choose


async def measure_others(session: AsyncSession, episode_id: int, loud: list[float]) -> None:
    """After a failed in-sync check: how well every other subtitle option of the file sits on the same speech."""
    from app.services import checks
    f = await file_of_episode(session, episode_id)
    if f is None:
        return
    c = await session.get(Collection, f.collection_id)
    await session.refresh(c, ["files"])
    await session.refresh(f, ["subtitles"])
    t = await torrent_of(session, c)
    files = {x.id: x for x in c.files}
    source = Path(t.save_path) / f.path

    def lines_of(o) -> list[media.Line]:
        if o.subtitle_source_code == "track":
            return media.track_lines(source, o.track_number)
        path = option_path(c, o, files, Path(t.save_path))
        return media.read_subtitle_file(path) if path and path.is_file() else []

    options = [o for o in f.subtitles if o.subtitle_source_code in ("track", "file")]
    texts = await asyncio.to_thread(lambda: {str(o.id): lines_of(o) for o in options})
    measured = checks.measure_options(loud, texts)
    for o in options:
        if str(o.id) in measured:
            offset, match = measured[str(o.id)]
            # an option far off the speech counts as no match, whatever share of its lines hit something
            o.sync_match = Decimal(str(match if abs(offset) <= checks.PASS_OFFSET else 0)).quantize(Decimal("0.001"))
    await session.flush()


# --- start, files finishing, done ----------------------------------------------------------------------------------

def is_picked(f: CollectionFile) -> bool:
    return f.collection_file_role_code == "episode" and not f.skipped_by_user and f.episode_number is not None \
        and f.collection_file_state_code != "skipped"


async def start(session: AsyncSession, c: Collection) -> list[int]:
    """Start: picked files download, the rest never. Returns the file indexes of picked files already whole on disk
    (a small file can arrive whole while it is read): no alert comes for those, the caller hands them on."""
    if c.collection_state_code != "ready":
        raise CollectionError("collection_started", 409)
    await session.refresh(c, ["files"])
    release = await session.get(AnimeSeasonRelease, c.anime_season_release_id)
    season_eps = {e.episode_number: e for e in (await session.scalars(select(AnimeEpisode).where(
        AnimeEpisode.anime_season_id == release.anime_season_id))).all()}
    picked = []
    for f in c.files:
        await session.refresh(f, ["subtitles"])
        if not is_picked(f):
            continue
        ep = season_eps.get(f.episode_number)
        if ep is not None and ep.anime_episode_state_code == "in_library" and not c.replace_existing:
            continue
        picked.append((f, ep))
    if not picked:
        raise CollectionError("collection_nothing_to_import")
    numbers = [f.episode_number for f, _ in picked]
    if len(set(numbers)) != len(numbers) or any(ep is None for _, ep in picked):
        raise CollectionError("collection_conflicts")
    if any(not picked_option(c, f)[2] for f, _ in picked):
        raise CollectionError("collection_subtitles_unpicked")
    t = await ensure_torrent(session, c)
    priorities = [0] * max(len(engine.files(t.id)), max(f.file_index for f in c.files) + 1)
    by_id = {f.id: f for f in c.files}
    for f, ep in picked:
        priorities[f.file_index] = 4
        o, _, _ = picked_option(c, f)
        if o is not None and o.source_collection_file_id in by_id:
            priorities[by_id[o.source_collection_file_id].file_index] = 4
        await session.execute(update(CollectionFile).where(CollectionFile.anime_episode_id == ep.id, CollectionFile.id != f.id)
                              .values(anime_episode_id=None))
        f.anime_episode_id, f.collection_file_state_code = ep.id, "waiting"
        if ep.anime_season_release_id is not None:
            session.add(AnimeEpisodeEvent(anime_episode_id=ep.id, anime_episode_event_type_code="release_replaced", description=release.title))
        ep.anime_season_release_id = None
        ep.anime_episode_state_code = "queued"
    for f in c.files:
        if f.collection_file_state_code == "planned":
            f.collection_file_state_code = "skipped"
    c.collection_state_code = "downloading"
    t.torrent_state_code = "downloading"
    await session.commit()
    engine.set_file_priorities(t.id, priorities)
    done = set(engine.complete_files(t.id))
    log.info("collection %s: started, %d episodes", c.id, len(picked))
    return [f.file_index for f, ep in picked if f.file_index in done]


async def file_finished(session: AsyncSession, torrent_id: int, file_index: int) -> int | None:
    """A picked file is complete: its episode goes to checking. Returns that episode's id."""
    t = await session.get(Torrent, torrent_id)
    c = await session.scalar(select(Collection).where(Collection.anime_season_release_id == t.anime_season_release_id)) if t else None
    if c is None or c.collection_state_code not in ("downloading", "processing"):
        return None
    f = await session.scalar(select(CollectionFile).where(CollectionFile.collection_id == c.id, CollectionFile.file_index == file_index))
    if f is None or f.anime_episode_id is None:
        return None
    ep = await session.get(AnimeEpisode, f.anime_episode_id)
    if ep is None or ep.anime_episode_state_code not in ("queued", "downloading", "failed"):
        return None
    ep.anime_episode_state_code, f.collection_file_state_code = "checking", "checking"
    await session.commit()
    log.info("collection %s/%s: downloaded", c.id, f.episode_number)
    return ep.id


async def finish_if_done(session: AsyncSession, collection_id: int) -> bool:
    c = await session.get(Collection, collection_id)
    if c is None or c.collection_state_code not in ("downloading", "processing"):
        return False
    rows = (await session.execute(select(CollectionFile, AnimeEpisode).join(AnimeEpisode, CollectionFile.anime_episode_id == AnimeEpisode.id)
                                  .where(CollectionFile.collection_id == c.id))).all()
    if all(ep.anime_episode_state_code == "in_library" for _, ep in rows):   # none left: every one took another release
        c.collection_state_code = "done"
        for f, _ in rows:
            f.collection_file_state_code = "in_library"
        await session.commit()
        log.info("collection %s: done, %d episodes", c.id, len(rows))
        return True
    return False


def remove_work(collection_id: int) -> None:
    shutil.rmtree(work_dir(collection_id), ignore_errors=True)
