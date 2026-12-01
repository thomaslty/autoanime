"""Backfill: the dmhy topic pages, then a generated collection read from a local seeder, planned and started."""
import asyncio
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select

from app import queue
from app.db import SessionLocal
from app.models import AnimeEpisode, Collection, CollectionFile
from app.services import catalog, collections, dmhy, media
from app.services.tvdb import TvdbEpisode
from tests.media_helpers import LAZY_LINES, LAZY_SPEECH, SIMPLIFIED, TRADITIONAL, make_pack, make_video
from tests.test_pipeline import NOTHING, SEES, run_worker, stack  # noqa: F401  (the same engine, 繁化姬 and AI)
from tests.torrent_helpers import Seeder, make_folder_torrent

PAGES = Path(__file__).parent / "data" / "dmhy"
TMDB = 999003


@pytest.mark.parametrize("page,hash_,count,first", [
    ("730232.html", "143e9f80c4fa1612621f7024ac8c6e2103cf4971", 12, "[Nekomoe kissaten][Girumasu][01][1080p][JPTC].mp4"),
    ("730522.html", "9a2fb177e30dd4018dd404e86ab126932fe51941", 26, "[BeanSub&FZSD&LoliHouse] BLEACH Sennen Kessen-hen - 27 [WebRip 1080p HEVC-10bit AAC ASSx2].mkv"),
    ("731828.html", "1864ba88d2a2b6911c6e780a6b63db5e14ff79a6", 176, "01 绁堛倞.flac"),
    ("731913.html", "0c57aa160354d29921b00ca80bc92461ac4e2e3f", 13, "Tongari Boushi no Atelier 2026 S01E01-[1080p][BDRIP][AV1.OPUS].mkv"),
])
def test_a_dmhy_topic_page_gives_its_title_hash_and_files(page, hash_, count, first):
    t = dmhy.parse_topic((PAGES / page).read_text(encoding="utf-8"), "https://share.dmhy.org/topics/view/" + page)
    assert t.info_hash == hash_ and len(t.files) == count and t.title and t.magnet.startswith("magnet:?")
    assert t.files[0][0].endswith(first) and t.files[0][1] > 0


def test_what_each_file_is_and_its_episode():
    bleach = [p for p, _ in dmhy.parse_topic((PAGES / "730522.html").read_text(encoding="utf-8")).files]
    assert [collections.episode_number_of(p) for p in bleach[:3]] == [27, 28, 29]
    assert collections.role_of(bleach[-1], 185241) == "subtitles"
    himejoshi = dmhy.parse_topic((PAGES / "731828.html").read_text(encoding="utf-8")).files
    roles = {collections.role_of(p, s) for p, s in himejoshi}
    assert {"episode", "extra", "music", "book"} <= roles
    assert collections.role_of("[Himejoshi] X/Menu/[Himejoshi] X - Menu Vol 1 (BD 1080p AV1).mkv", 72 << 20) == "extra"
    assert collections.episode_number_of("Tongari Boushi no Atelier 2026 S01E07-[1080p][BDRIP][AV1.OPUS].mkv") == 7


def test_a_track_too_short_to_tell_takes_its_language_from_the_same_track_in_another_episode():
    # 死亡遊戯で飯を食う BD: ep 1's part read holds no line of SweetSub's tracks (20 tracks, FLAC); ep 3's does
    def read(*tracks):
        return {"tracks": [collections.Option("track", lang, track=n, title=title) for n, title, lang in tracks]}
    found = {"subs": [],
             1: read((2, "Himejoshi · NF", "other"), (3, "SweetSub", "other"), (4, "SweetSub", "other"), (5, "English", "other")),
             3: read((2, "Himejoshi · NF", "other"), (3, "SweetSub", "zh-Hans"), (4, "SweetSub", "zh-Hant"), (5, "English", "other")),
             4: {"probe": None, "tracks": [], "sample": None}}
    collections.fill_from_other_episodes(found)
    assert [o.language for o in found[1]["tracks"]] == ["other", "zh-Hans", "zh-Hant", "other"]


def test_the_season_comes_from_the_title_else_the_episode_count():
    assert collections.season_fit("[Group] Show S2 [01-12]", None, {1: 12, 2: 12})[0] == 2
    assert collections.season_fit("[Group] BLEACH [27-50 合集]", None, {1: 20, 16: 26, 17: 52}) == (17, 0.9, None)


async def seeded_pack(stack, root: Path, title: str, count: int) -> tuple[int, Seeder]:
    """The test show (episodes 1..count) and a collection read from a seeder of `root`. Returns the collection id."""
    torrent, info_hash = make_folder_torrent(root)
    seeder = Seeder(torrent, root.parent)
    stack["seeders"].append(seeder)
    async with SessionLocal() as session:
        anime = await catalog.ensure_anime(session, tmdb_id=TMDB, tvdb_id=None, name_zh="測試動畫", name_original="テスト",
                                           name_en="Test Anime", year=2026)
        await catalog.ensure_season(session, anime, 1, [TvdbEpisode(1, n, f"Episode {n}", date(2026, 1, n)) for n in range(1, count + 1)],
                                    mode="manual")
        c = await collections.add(session, url=seeder.magnet(info_hash, title), tmdb_id=TMDB)
        await session.commit()
        assert await asyncio.wait_for(collections.read(session, c), 90) == "ready"
        return c.id, seeder


async def plan(collection_id: int) -> dict[int, tuple[str, str | None, int | None, str]]:
    """episode → (source, language, track, who) of each episode file's suggestion."""
    async with SessionLocal() as session:
        c = await session.get(Collection, collection_id)
        await session.refresh(c, ["files"])
        out = {}
        for f in c.files:
            if f.collection_file_role_code != "episode":
                continue
            await session.refresh(f, ["subtitles"])
            o, who, _ = collections.picked_option(c, f)
            out[f.episode_number] = (o.subtitle_source_code, o.subtitle_language_code, o.track_number, who)
        return out


async def test_a_pack_reads_to_ready_with_each_files_tracks_and_ep_3s_swapped_tracks_caught(stack, tmp_path):
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01-03]", "測試動畫", 3, seconds=4,
                     tracks=[("简体中文", "chi", SIMPLIFIED), ("繁體中文", "chi", TRADITIONAL)], swapped=[3],
                     zip_subs={".sc": SIMPLIFIED, ".tc": TRADITIONAL})
    cid, _ = await seeded_pack(stack, root, "[Test] 測試動畫 [01-03][1080p][简繁内封]", 3)
    async with SessionLocal() as session:
        c = await session.get(Collection, cid)
        await session.refresh(c, ["files"])
        roles = sorted((f.collection_file_role_code, f.episode_number) for f in c.files)
        ep1 = next(f for f in c.files if f.episode_number == 1)
        await session.refresh(ep1, ["subtitles"])
        options = sorted((o.subtitle_source_code, o.subtitle_language_code) for o in ep1.subtitles)
    assert c.collection_state_code == "ready" and c.collection_step_code is None
    assert roles == [("episode", 1), ("episode", 2), ("episode", 3), ("subtitles", None)]
    assert options == [("burned_in", None), ("file", "zh-Hans"), ("file", "zh-Hant"), ("track", "zh-Hans"), ("track", "zh-Hant")]
    assert (ep1.video_codec, ep1.video_bit_depth) == ("hevc", 10)
    # the Traditional track is #3, except on ep 3 where the text says #2 is Traditional
    assert await plan(cid) == {1: ("track", "zh-Hant", 3, "code"), 2: ("track", "zh-Hant", 3, "code"), 3: ("track", "zh-Hant", 2, "code")}


async def test_with_the_ai_off_a_burned_in_only_pack_waits_for_you(stack, tmp_path, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "llm_base_url", "")
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01-02]", "測試動畫", 2, seconds=3, codec="h264", ten_bit=False)
    cid, _ = await seeded_pack(stack, root, "【喵萌奶茶屋】[測試動畫][01-02][1080p][繁日雙語]", 2)
    assert await plan(cid) == {1: ("burned_in", "zh-Hant", None, "you"), 2: ("burned_in", "zh-Hant", None, "you")}
    async with SessionLocal() as session:
        c = await session.get(Collection, cid)
        with pytest.raises(collections.CollectionError) as e:
            await collections.start(session, c)
        assert e.value.code == "collection_subtitles_unpicked"


def small_parts(monkeypatch, root: Path) -> None:
    """A read of the small test files the way a read of a 24-minute episode goes: a little of the start, and a quarter
    of the file from its middle."""
    monkeypatch.setattr(collections, "HEADER_BYTES", 64 * 1024)
    monkeypatch.setattr(collections, "MIDDLE_BYTES", next(root.glob("*.mkv")).stat().st_size // 4)


def test_a_read_fetches_the_start_and_the_middle_of_each_episode():
    MB = 1024 * 1024
    parts, whole = collections.read_plan([(0, "S/[G] Show - 01 [1080p].mkv", 1200 * MB), (1, "S/Subs.zip", MB),
                                          (2, "S/[G] Show - 02 [1080p].mkv", 10 * MB)])
    assert parts == {0: [(0, 4 * MB), (592 * MB, 608 * MB)], 2: [(0, 4 * MB), (0, 10 * MB)]}
    assert whole == [1]


def test_a_read_keeps_the_real_times_of_the_middle_lines_when_fonts_fill_the_start(tmp_path, monkeypatch):
    # fan-sub mkvs keep their fonts in front: the start holds no video, and ffmpeg would count time from the middle
    whole = make_video(tmp_path / "ep.mkv", seconds=60, codec="h264", ten_bit=False, tracks=[("繁體中文", "chi", LAZY_LINES)],
                       speech=LAZY_SPEECH, font_bytes=1_000_000)
    monkeypatch.setattr(collections, "HEADER_BYTES", 64 * 1024)
    monkeypatch.setattr(collections, "MIDDLE_BYTES", whole.stat().st_size // 4)
    sample = collections._copy_parts(whole, tmp_path / "sample.mkv", collections.parts_of_episode(whole.stat().st_size))
    lines = collections._sample_lines(sample, 2)
    assert lines and all(15 <= l.start <= 45 for l in lines)
    assert media.language_of_lines(lines, 60) == "zh-Hant"


async def test_a_pack_that_sings_its_opening_in_simplified_is_read_as_traditional_from_the_middle(stack, tmp_path, monkeypatch):
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01]", "測試動畫", 1, seconds=60, codec="h264", ten_bit=False,
                     tracks=[("繁體中文", "chi", LAZY_LINES)], speech=LAZY_SPEECH)
    small_parts(monkeypatch, root)
    cid, _ = await seeded_pack(stack, root, "[Test] 測試動畫 [01][繁日内封]", 1)
    assert await plan(cid) == {1: ("track", "zh-Hant", 2, "code")}


async def test_with_the_ai_on_the_picture_frames_come_from_the_middle_of_each_file(stack, tmp_path, monkeypatch):
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01]", "測試動畫", 1, seconds=60, codec="h264", ten_bit=False)
    small_parts(monkeypatch, root)
    cid, _ = await seeded_pack(stack, root, "【喵萌奶茶屋】[測試動畫][01][1080p][繁日雙語]", 1)
    images = [sum(1 for m in c["messages"] for part in (m["content"] if isinstance(m["content"], list) else [])
                  if part.get("type") == "image_url") for c in stack["ai"].calls]
    assert [n for n in images if n] == [3]   # one AI call, with all 3 frames
    assert await plan(cid) == {1: ("burned_in", "zh-Hant", None, "llm")}


async def test_the_same_link_twice_points_at_the_first_collection(stack, tmp_path):
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01]", "測試動畫", 1, seconds=3, codec="h264", ten_bit=False)
    cid, seeder = await seeded_pack(stack, root, "[Test] 測試動畫 [01][CHT]", 1)
    torrent, info_hash = make_folder_torrent(root)
    async with SessionLocal() as session:
        with pytest.raises(collections.CollectionError) as e:
            await collections.add(session, url=seeder.magnet(info_hash, "again"), tmdb_id=TMDB)
    assert (e.value.code, e.value.detail) == ("collection_exists", {"id": cid})
