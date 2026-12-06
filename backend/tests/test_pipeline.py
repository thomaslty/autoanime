"""A finished download goes through check_media → (convert_episode → checks) → import_episode, with the real engine,
real small videos, a local 繁化姬 and a local AI."""
import asyncio
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from app import queue
from app.api.shapes import load_seasons, episode_json
from app.config import get_settings
from app.db import SessionLocal
from app.models import AnimeEpisode, AnimeEpisodeEvent, AnimeEpisodeMedia, AnimeEpisodeMediaSubtitle, AnimeSeason, AnimeSeasonRelease
from app.services import catalog, downloads, media, pipeline, settings_row
from app.services.tvdb import TvdbEpisode
from tests import llm_server
from tests.llm_server import LlmServer
from tests.media_helpers import SIMPLIFIED, TRADITIONAL, make_video
from tests.torrent_helpers import Seeder, make_torrent
from tests.zhconvert_server import ZhconvertServer

SEES = {"seen": True, "traditional": True, "confidence": 0.92, "reason": "畫面下方有繁體字幕"}
NOTHING = {"seen": False, "traditional": False, "confidence": 0.9, "reason": "3 張截圖都沒有字幕"}
DONE = ("in_library", "needs_review", "failed", "waiting_convert")


@pytest.fixture
async def stack(tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "library_dir", tmp_path / "media")
    monkeypatch.setattr(s, "downloads_dir", tmp_path / "downloads")
    (tmp_path / "media").mkdir()
    zh, ai = ZhconvertServer(), LlmServer(SEES)
    monkeypatch.setattr(s, "zhconvert_url", zh.url)
    llm_server.use(monkeypatch, ai)
    seeders = []
    await downloads.start(interface="127.0.0.1", dht=False, listen_port=0)
    async with queue.proc_app.open_async():
        yield {"tmp": tmp_path, "zh": zh, "ai": ai, "seeders": seeders}
    await asyncio.to_thread(downloads.stop)
    for x in seeders:
        x.close()
    zh.close()
    ai.close()


async def run_worker():
    await queue.proc_app.run_worker_async(queues=queue.QUEUES, wait=False, install_signal_handlers=False, listen_notify=False)


async def download(stack, title: str, video) -> int:
    """Episode 1 of a test show gets `title` as its release, seeded with `video`, and downloads."""
    torrent, info_hash = make_torrent(stack["tmp"] / "seed", title + video.suffix, content=video)
    seeder = Seeder(torrent, stack["tmp"] / "seed")
    stack["seeders"].append(seeder)
    async with SessionLocal() as session:
        anime = await catalog.ensure_anime(session, tmdb_id=999002, tvdb_id=999002, name_zh="測試動畫", name_original="テスト",
                                           name_en="Test Anime", year=2026)
        season = await catalog.ensure_season(session, anime, 1, [TvdbEpisode(1, 1, "The Beginning", date(2026, 10, 4))])
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.anime_season_id == season.id))
        release = AnimeSeasonRelease(anime_season_id=season.id, anime_episode_id=ep.id, release_source_code="magnet", title=title,
                                     info_hash=info_hash, magnet_uri=seeder.magnet(info_hash, "ep1"), published_time=datetime.now(UTC))
        session.add(release)
        await session.flush()
        ep.anime_season_release_id, ep.anime_episode_state_code = release.id, "queued"
        await session.commit()
        await downloads.start_download(session, ep)
        return ep.id


async def settle(episode_id: int, until=DONE) -> AnimeEpisode:
    for _ in range(240):
        await run_worker()
        async with SessionLocal() as session:
            ep = await session.get(AnimeEpisode, episode_id)
        if ep.anime_episode_state_code in until:
            return ep
        await asyncio.sleep(0.25)
    raise AssertionError(f"episode stuck at {ep.anime_episode_state_code}")


async def shown(episode_id: int) -> dict:
    async with SessionLocal() as session:
        ep = await session.get(AnimeEpisode, episode_id)
        data = (await load_seasons(session, [ep.anime_season_id]))[ep.anime_season_id]
        return episode_json(data, ep, False)


JIANFAN = "[沸班亚马制作组] 測試動畫 - 01 [CR WebRip 1080p H265 Veryslow AAC][简繁内封字幕]"


async def pick(episode_id: int, season: str | None = None, episode: str | None = None) -> None:
    """The season's subtitle pick (None: leave it) and the episode's own (None: follow the season), before the check runs."""
    async with SessionLocal() as session:
        ep = await session.get(AnimeEpisode, episode_id)
        if season:
            (await session.get(AnimeSeason, ep.anime_season_id)).subtitle_choice_code = season
        ep.subtitle_choice_code = episode
        await session.commit()


async def tracks_read(episode_id: int) -> list[tuple[int, str]]:
    async with SessionLocal() as session:
        return [tuple(r) for r in (await session.execute(
            select(AnimeEpisodeMediaSubtitle.subtitle_track_number, AnimeEpisodeMediaSubtitle.subtitle_language_code)
            .join(AnimeEpisodeMedia, AnimeEpisodeMedia.id == AnimeEpisodeMediaSubtitle.anime_episode_media_id)
            .where(AnimeEpisodeMedia.anime_episode_id == episode_id).order_by(AnimeEpisodeMediaSubtitle.subtitle_track_number))).all()]


def two_tracks(stack, name: str):
    return make_video(stack["tmp"] / name, seconds=4, tracks=[("繁體中文", "chi", TRADITIONAL), ("简体中文", "chi", SIMPLIFIED)])


async def test_keep_puts_the_mkv_in_as_downloaded(stack):
    video = two_tracks(stack, "keep.mkv")
    episode_id = await download(stack, JIANFAN, video)
    await pick(episode_id, season="keep")
    ep = await settle(episode_id)
    assert ep.anime_episode_state_code == "in_library" and ep.file_path.endswith(".mkv")
    from pathlib import Path
    assert Path(ep.file_path).read_bytes() == video.read_bytes()
    assert len(media.probe(ep.file_path).subtitles) == 2
    j = (await shown(ep.id))["media"]
    assert (j["plan"], j["subtitles"]["from"], j["converted"]) == ("none", "track", False)
    assert [lang for _, lang in await tracks_read(ep.id)] == ["zh-Hant", "zh-Hans"]
    assert stack["zh"].calls == []


async def test_simplified_pick_burns_the_simplified_track(stack):
    video = two_tracks(stack, "simplified.mkv")
    episode_id = await download(stack, JIANFAN, video)
    await pick(episode_id, episode="track:zh-Hans")
    ep = await settle(episode_id)
    assert ep.anime_episode_state_code == "in_library" and ep.file_path.endswith(".mp4")
    simplified_track = dict((lang, n) for n, lang in await tracks_read(ep.id))["zh-Hans"]
    async with SessionLocal() as session:
        m = await pipeline.media_of(session, ep.id)
    assert (m.media_plan_code, m.subtitle_language_code, m.subtitle_track_number) == ("convert_burn_in", "zh-Hans", simplified_track)
    assert len(stack["zh"].calls) == 1


async def test_an_episode_pick_beats_the_season(stack):
    video = two_tracks(stack, "episode.mkv")
    episode_id = await download(stack, JIANFAN, video)
    await pick(episode_id, season="keep", episode="track:zh-Hant")
    ep = await settle(episode_id)
    assert ep.anime_episode_state_code == "in_library" and ep.file_path.endswith(".mp4")
    j = (await shown(ep.id))["media"]
    assert (j["plan"], j["subtitles"]["language"], j["converted"]) == ("burn_in", "zh-Hant", True)
    assert stack["zh"].calls == []


async def test_a_hevc_file_with_a_simplified_track_lands_as_h264_mp4_after_three_checks(stack):
    video = make_video(stack["tmp"] / "src.mkv", tracks=[("简体中文", "chi", SIMPLIFIED)])
    ep = await settle(await download(stack, "[喵萌奶茶屋] 測試動畫 - 01 [1080p][简日内封]", video))
    assert ep.anime_episode_state_code == "in_library" and ep.file_path.endswith(".mp4")
    out = media.probe(ep.file_path)
    assert (out.video_codec, out.pix_fmt, out.subtitles) == ("h264", "yuv420p", [])
    j = (await shown(ep.id))["media"]
    assert (j["plan"], j["subtitles"]["from"], j["subtitles"]["language"], j["converted"]) == ("convert_burn_in", "track", "zh-Hans", True)
    assert {k: j["check"][k]["ok"] for k in ("traditional", "sync", "picture")} == {"traditional": True, "sync": True, "picture": True}
    assert j["check"]["sync"]["offset"] == 0.0 and len(stack["zh"].calls) == 1
    assert not list((stack["tmp"] / "downloads" / ".autoanime" / "work").iterdir())  # the converted copy is gone after the import


async def test_an_h264_file_with_traditional_on_the_picture_goes_in_untouched(stack):
    video = make_video(stack["tmp"] / "ani.mp4", seconds=3, codec="h264", ten_bit=False)
    ep = await settle(await download(stack, "[ANi] 測試動畫 - 01 [1080P][Baha][WEB-DL][AAC AVC][CHT]", video))
    assert ep.anime_episode_state_code == "in_library"
    from pathlib import Path
    assert Path(ep.file_path).read_bytes() == video.read_bytes()
    j = (await shown(ep.id))["media"]
    assert (j["plan"], j["subtitles"]["from"], j["check"]) == ("none", "burned_in", None)
    assert stack["ai"].calls == [] and stack["zh"].calls == []


async def test_a_raw_waits_for_you_and_keep_puts_it_in_as_it_is(stack):
    stack["ai"].reply = NOTHING
    video = make_video(stack["tmp"] / "raw.mp4", seconds=3, codec="h264", ten_bit=False)
    ep = await settle(await download(stack, "[Ohys-Raws] Test Anime - 01 (BS11 1280x720 x264 AAC)", video))
    assert ep.anime_episode_state_code == "needs_review"
    j = await shown(ep.id)
    assert (j["media"]["plan"], j["media"]["subtitles"]["from"], j["media"]["subtitles"]["decidedBy"]) == ("hold", "none", "llm")
    assert j["media"]["subtitles"]["note"] == "3 張截圖都沒有字幕"
    async with SessionLocal() as session:
        row = await session.get(AnimeEpisode, ep.id)
        assert await pipeline.keep(session, row)
        torrent_id = (await pipeline.torrent_of(session, row)).id
    await queue.queue_media("import_episode", ep.id, torrent_id)
    ep = await settle(ep.id, ("in_library",))
    async with SessionLocal() as session:
        kinds = (await session.scalars(select(AnimeEpisodeEvent.anime_episode_event_type_code)
                                       .where(AnimeEpisodeEvent.anime_episode_id == ep.id))).all()
    assert "kept_as_is" in kinds and (await shown(ep.id))["media"]["kept"] is True


async def test_zhconvert_down_waits_with_a_retry_time_and_retry_finishes_it(stack):
    stack["zh"].answer = 503
    video = make_video(stack["tmp"] / "src.mkv", seconds=4, tracks=[("简体中文", "chi", SIMPLIFIED)])
    ep = await settle(await download(stack, "[喵萌奶茶屋] 測試動畫 - 01 [1080p][简日内封]", video))
    j = await shown(ep.id)
    assert ep.anime_episode_state_code == "waiting_convert"
    assert j["media"]["error"]["code"] == "zhconvert_unreachable" and j["media"]["nextRetryAt"]
    stack["zh"].answer = None
    async with SessionLocal() as session:
        assert await pipeline.retry(session, await session.get(AnimeEpisode, ep.id)) == "convert_episode"
    await queue.queue_media("convert_episode", ep.id)
    ep = await settle(ep.id, ("in_library", "needs_review", "failed"))
    assert ep.anime_episode_state_code == "in_library"


async def test_a_failed_convert_keeps_its_download_and_a_retry_with_the_download_gone_fails_instead_of_hanging(stack):
    stack["zh"].answer = 503
    video = make_video(stack["tmp"] / "src.mkv", seconds=4, tracks=[("简体中文", "chi", SIMPLIFIED)])
    ep = await settle(await download(stack, "[喵萌奶茶屋] 測試動畫 - 01 [1080p][简日内封]", video))
    assert ep.anime_episode_state_code == "waiting_convert"
    async with SessionLocal() as session:
        (await session.get(AnimeEpisode, ep.id)).anime_episode_state_code = "failed"   # 繁化姬 stayed down past the last try
        s = await settings_row.load(session)
        s.seeding_ratio, s.seeding_days = 0, 0
        await session.commit()
    assert await queue.tick_seeding(0) == 0   # the download stays for Retry, though its seeding time is up
    for f in (stack["tmp"] / "downloads").rglob("*.mkv"):
        f.unlink()   # gone anyway, deleted by hand
    stack["zh"].answer = None
    async with SessionLocal() as session:
        assert await pipeline.retry(session, await session.get(AnimeEpisode, ep.id)) == "convert_episode"
    await queue.queue_media("convert_episode", ep.id)
    ep = await settle(ep.id, ("in_library", "needs_review", "failed"))
    assert ep.anime_episode_state_code == "failed" and (await shown(ep.id))["media"]["error"]["code"] == "media_unreadable"
