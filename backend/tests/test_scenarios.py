"""The three ways Traditional subtitles reach the picture, end to end with the real engine, small real videos,
a local 繁化姬 and a local AI:
  1. subtitles inside the mkv: a Traditional track burned in; a Simplified-only track converted to Traditional, then burned in
  2. subtitles outside the video, in a .zip or a loose .ass: the same two
  3. subtitles already on the picture: the release title saying Traditional (CHT, 繁體, 繁日雙語) is enough
"""
from pathlib import Path

import pytest
from sqlalchemy import select

from app import queue
from app.db import SessionLocal
from app.models import AnimeEpisode, Collection, CollectionFile
from app.services import collections, media
from tests.media_helpers import (LAZY_LINES, LAZY_SPEECH, SIMPLIFIED, TRADITIONAL, bottom_strip, difference, make_pack,
                                 make_video)
from tests.test_collections import seeded_pack
from tests.test_pipeline import DONE, SEES, download, run_worker, settle, shown, stack  # noqa: F401

DURING_A_LINE, BETWEEN_LINES = 1.6, 3.0   # media_helpers.SPEECH: lines at 1.0–2.2 and 3.6–4.8


def assert_burned_in(source: Path, result: str):
    """The bottom of the picture changed where a line shows, and not between lines."""
    during = difference(bottom_strip(source, DURING_A_LINE), bottom_strip(Path(result), DURING_A_LINE))
    between = difference(bottom_strip(source, BETWEEN_LINES), bottom_strip(Path(result), BETWEEN_LINES))
    assert during > between + 3, f"no subtitles on the picture: {during:.1f} during a line, {between:.1f} between lines"


def assert_h264_mp4(result: str):
    p = media.probe(result)
    assert result.endswith(".mp4") and (p.video_codec, p.pix_fmt, p.subtitles) == ("h264", "yuv420p", [])


async def backfill(stack, root: Path, title: str, count: int, pick=None) -> dict[int, AnimeEpisode]:
    """Read the pack, optionally pick (source, language) for every episode, Start, and run every job to the end."""
    cid, _ = await seeded_pack(stack, root, title, count)
    async with SessionLocal() as session:
        c = await session.get(Collection, cid)
        await session.refresh(c, ["files"])
        for f in c.files:
            await session.refresh(f, ["subtitles"])
            if pick and f.collection_file_role_code == "episode":
                f.chosen_collection_file_subtitle_id = next(o.id for o in f.subtitles
                                                            if (o.subtitle_source_code, o.subtitle_language_code) == pick)
        await session.commit()
        whole = await collections.start(session, c)
        t = await collections.torrent_of(session, c)
    for index in whole:
        await queue.collection_file_finished(t.id, index)
    async with SessionLocal() as session:
        ids = (await session.scalars(select(CollectionFile.anime_episode_id).where(CollectionFile.collection_id == cid,
                                                                                   CollectionFile.anime_episode_id.is_not(None)))).all()
    assert len(ids) == count
    eps = {}
    for episode_id in ids:
        ep = await settle(episode_id, ("in_library", "needs_review", "failed"))
        eps[ep.episode_number] = ep
    async with SessionLocal() as session:
        assert (await session.get(Collection, cid)).collection_state_code == "done"
    return eps


def checks_of(j: dict) -> dict:
    return {k: (v.get("ok") if "ok" in v else v.get("skipped")) for k, v in j["media"]["check"].items() if k != "ok"}


# --- 1. subtitles inside the mkv -----------------------------------------------------------------------------------

async def test_1a_a_traditional_track_in_the_mkv_is_burned_in_without_zhconvert(stack):
    video = make_video(stack["tmp"] / "trad.mkv", seconds=6, tracks=[("繁體中文", "chi", TRADITIONAL)])
    ep = await settle(await download(stack, "[Group] 測試動畫 - 01 [1080p][繁日内封]", video))
    assert ep.anime_episode_state_code == "in_library"
    assert_h264_mp4(ep.file_path)
    assert_burned_in(video, ep.file_path)
    j = await shown(ep.id)
    assert (j["media"]["plan"], j["media"]["subtitles"]["from"], j["media"]["subtitles"]["language"]) == ("burn_in", "track", "zh-Hant")
    assert checks_of(j) == {"traditional": True, "sync": True, "picture": True}
    assert stack["zh"].calls == []


async def test_1b_a_simplified_only_track_is_converted_to_traditional_then_burned_in(stack):
    video = make_video(stack["tmp"] / "simp.mkv", seconds=6, tracks=[("简体中文", "chi", SIMPLIFIED)])
    ep = await settle(await download(stack, "[Group] 測試動畫 - 01 [1080p][简日内封]", video))
    assert ep.anime_episode_state_code == "in_library"
    assert_h264_mp4(ep.file_path)
    assert_burned_in(video, ep.file_path)
    j = await shown(ep.id)
    assert (j["media"]["plan"], j["media"]["subtitles"]["language"]) == ("convert_burn_in", "zh-Hans")
    assert checks_of(j) == {"traditional": True, "sync": True, "picture": True}
    sent = stack["zh"].calls[0]
    assert sent["converter"] == "Taiwan" and SIMPLIFIED[1] in sent["text"]   # 繁化姬 got the Simplified lines


async def test_1c_a_pack_with_both_tracks_burns_in_the_traditional_one(stack, tmp_path):
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01-02]", "測試動畫", 2, seconds=5,
                     tracks=[("简体中文", "chi", SIMPLIFIED), ("繁體中文", "chi", TRADITIONAL)])
    eps = await backfill(stack, root, "[Test] 測試動畫 [01-02][简繁内封]", 2)
    for n, ep in eps.items():
        assert ep.anime_episode_state_code == "in_library", n
        assert_burned_in(next(root.glob(f"*- {n:02d} *.mkv")), ep.file_path)
        assert (await shown(ep.id))["media"]["subtitles"]["language"] == "zh-Hant"
    assert stack["zh"].calls == []


async def test_1d_a_traditional_track_whose_opening_is_simplified_is_burned_in_as_traditional(stack):
    # a lazy group: the opening sung in Simplified, the episode in Traditional; the middle of the episode decides
    video = make_video(stack["tmp"] / "lazy.mkv", seconds=60, codec="h264", ten_bit=False, tracks=[("繁體中文", "chi", LAZY_LINES)],
                       speech=LAZY_SPEECH)
    ep = await settle(await download(stack, "[Group] 測試動畫 - 01 [1080p][繁日内封]", video))
    assert ep.anime_episode_state_code == "in_library"
    j = await shown(ep.id)
    assert (j["media"]["plan"], j["media"]["subtitles"]["from"], j["media"]["subtitles"]["language"]) == ("burn_in", "track", "zh-Hant")
    assert checks_of(j)["traditional"] is True
    assert stack["zh"].calls == []


# --- 2. subtitles outside the video --------------------------------------------------------------------------------

async def test_2a_a_traditional_ass_from_the_zip_is_burned_in(stack, tmp_path):
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01-02]", "測試動畫", 2, seconds=5,
                     zip_subs={".sc": SIMPLIFIED, ".tc": TRADITIONAL})
    eps = await backfill(stack, root, "[Test] 測試動畫 [01-02][简繁外挂]", 2)
    for n, ep in eps.items():
        assert ep.anime_episode_state_code == "in_library", n
        assert_h264_mp4(ep.file_path)
        assert_burned_in(next(root.glob(f"*- {n:02d} *.mkv")), ep.file_path)
        j = await shown(ep.id)
        assert (j["media"]["plan"], j["media"]["subtitles"]["from"], j["media"]["subtitles"]["language"]) == ("burn_in", "file", "zh-Hant")
        assert j["media"]["subtitles"]["label"].endswith(f"- {n:02d}.tc.ass")
    assert stack["zh"].calls == []


async def test_2b_a_simplified_ass_from_the_zip_is_converted_then_burned_in(stack, tmp_path):
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01]", "測試動畫", 1, seconds=5,
                     zip_subs={".sc": SIMPLIFIED, ".tc": TRADITIONAL})
    eps = await backfill(stack, root, "[Test] 測試動畫 [01][简繁外挂]", 1, pick=("file", "zh-Hans"))   # you pick the 简 file
    j = await shown(eps[1].id)
    assert eps[1].anime_episode_state_code == "in_library"
    assert_burned_in(next(root.glob("*.mkv")), eps[1].file_path)
    assert (j["media"]["plan"], j["media"]["subtitles"]["from"]) == ("convert_burn_in", "file")
    assert checks_of(j)["traditional"] is True and SIMPLIFIED[0] in stack["zh"].calls[0]["text"]


async def test_2c_a_loose_simplified_ass_next_to_the_video_is_converted_then_burned_in(stack, tmp_path):
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01-02]", "測試動畫", 2, seconds=5, loose_subs={".chs": SIMPLIFIED})
    eps = await backfill(stack, root, "[Test] 測試動畫 [01-02][简体外挂]", 2)
    for n, ep in eps.items():
        assert ep.anime_episode_state_code == "in_library", n
        assert_burned_in(next(root.glob(f"*- {n:02d} *.mkv")), ep.file_path)
        j = await shown(ep.id)
        assert (j["media"]["plan"], j["media"]["subtitles"]["from"], j["media"]["subtitles"]["label"]) == \
            ("convert_burn_in", "file", f"[Test] 測試動畫 - {n:02d}.chs.ass")
        assert checks_of(j)["traditional"] is True
    assert len(stack["zh"].calls) == 2


# --- 3. subtitles already on the picture ---------------------------------------------------------------------------

@pytest.mark.parametrize("title", [
    "[ANi] 測試動畫 - 01 [1080P][Baha][WEB-DL][AAC AVC][CHT]",
    "[Group] 測試動畫 - 01 [1080p][繁體]",
    "【喵萌奶茶屋】[測試動畫][01][1080p][繁日雙語]",
    "[Group] 測試動畫 - 01 [BIG5][1080p]",
])
def test_3a_a_title_saying_traditional_means_traditional_subtitles_on_the_picture(title):
    assert media.title_hint(title) == ("burned_in", "zh-Hant")


@pytest.mark.parametrize("title", ["[Group] 測試動畫 - 01 [简体][1080p]", "[Ohys-Raws] Test - 01 (BS11 1280x720 x264 AAC)"])
def test_3b_a_title_saying_simplified_or_nothing_is_not_taken_as_traditional(title):
    assert media.title_hint(title) != ("burned_in", "zh-Hant")


async def test_3c_an_h264_file_whose_title_says_traditional_goes_in_untouched_with_no_ai_and_no_zhconvert(stack):
    video = make_video(stack["tmp"] / "ani.mp4", seconds=3, codec="h264", ten_bit=False)
    ep = await settle(await download(stack, "[ANi] 測試動畫 - 01 [1080P][Baha][WEB-DL][AAC AVC][CHT]", video))
    assert ep.anime_episode_state_code == "in_library" and Path(ep.file_path).read_bytes() == video.read_bytes()
    j = await shown(ep.id)
    assert (j["media"]["plan"], j["media"]["subtitles"]["from"], j["media"]["subtitles"]["language"]) == ("none", "burned_in", "zh-Hant")
    assert stack["ai"].calls == [] and stack["zh"].calls == []


async def test_3d_a_hevc_pack_whose_title_says_traditional_is_only_re_encoded(stack, tmp_path):
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01-02]", "測試動畫", 2, seconds=3)   # HEVC 10-bit, nothing to burn
    eps = await backfill(stack, root, "【喵萌奶茶屋】[測試動畫][01-02][1080p][繁日雙語]", 2)
    for n, ep in eps.items():
        assert ep.anime_episode_state_code == "in_library", n
        assert_h264_mp4(ep.file_path)
        j = await shown(ep.id)
        assert (j["media"]["plan"], j["media"]["subtitles"]["from"], j["media"]["subtitles"]["language"]) == ("transcode", "burned_in", "zh-Hant")
        assert checks_of(j) == {"traditional": "rename", "sync": "rename", "picture": True}
    assert stack["zh"].calls == []
