from pathlib import Path

import pytest

from app.services import dmhy, titles

FEEDS = Path(__file__).parent / "data" / "feeds"
ANI_SUFFIX = "[1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]"
TAIKONG = "一覺醒來就有了最強裝備跟太空船 決定以自家獨棟建築為目標當傭兵自由過活"


def feed(name):
    return dmhy.parse_feed((FEEDS / f"{name}.xml").read_text())


def test_server_filter_matches_taikongchuan_01_to_09_with_the_repost():
    flt = f"{TAIKONG} - :ep: {ANI_SUFFIX}"
    found = {titles.match(flt, i.title)[1] for i in feed("ani_taikongchuan") if titles.match(flt, i.title)}
    assert found == set(range(1, 10))
    repost = next(i for i in feed("ani_taikongchuan") if i.title.startswith("[搬運]"))
    assert titles.match(flt, repost.title) == (2, 2)


def test_frieren_season_2_reads_29_to_38_and_offset_28_gives_1_to_10():
    flt = f"Sousou no Frieren S02 /  葬送的芙莉蓮 第二季 - :ep: {ANI_SUFFIX}"
    eps = sorted(titles.match(flt, i.title, offset=28)[1] for i in feed("ani_frieren") if titles.match(flt, i.title, offset=28))
    assert eps == list(range(1, 11))


def test_resolution_and_month_are_never_an_episode():
    assert titles.parse("[Skymoon-Raws] 怒火雞頭 / Rooster Fighter - 12 [ViuTV][WEB-DL][CHT][1080p][AVC AAC]").episode == 12
    p = titles.parse("【喵萌奶茶屋】★10月新番★[藥師少女的獨語 / 藥屋少女的呢喃 / Kusuriya no Hitorigoto][55][1080p][繁日雙語]")
    assert (p.group, p.episode, p.resolution, p.subtitles) == ("喵萌奶茶屋", 55, "1080p", "繁日")


@pytest.mark.parametrize("title, rng", [
    ("[DBD-Raws][药屋少女的呢喃 第二季/Kusuriya no Hitorigoto S2][01-24TV全集+SP][1080P][BDRip][HEVC-10bit]", (1, 24)),
    ("[漫猫字幕社&猫恋汉化组][1月新番][药屋少女的呢喃][Kusuriya no Hitorigoto][25-48][1080P][MP4][GB&JP][简日双语]", (25, 48)),
    ("[ANi] 水屬性的魔法使 [01-12][1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]", (1, 12)),
])
def test_packs_are_ranges(title, rng):
    p = titles.parse(title)
    assert p.is_pack and p.episode_range == rng and p.episode is None


def test_season_words():
    assert titles.parse("[ANi] Sousou no Frieren S02 /  葬送的芙莉蓮 第二季 - 38 [1080P]").season == 2
    assert titles.parse("[綠茶字幕組] 藥屋少女的呢喃 第三季 / Kusuriya no Hitorigoto [53][WebRip][1080p]").season == 3
    assert titles.parse("Re꞉ Zero kara Hajimeru Isekai Seikatsu 4th Season [16][WebRip 1080p AVC AAC][繁體]").season == 4


def test_absolute_number_in_brackets():
    p = titles.parse("【豌豆字幕組】[藥屋少女的呢喃（藥師少女的獨語）/ Kusuriya no Hitorigoto S3][09(57)][繁體][1080P][MP4]")
    assert (p.episode, p.episode_absolute, p.season, p.group) == (9, 57, 3, "豌豆字幕組")


def test_built_filter_matches_every_episode_of_its_group_and_not_the_simplified_twin():
    items = feed("yaowu")
    trad = [i for i in items if i.title.startswith("【豌豆字幕組】") and "S3]" in i.title]
    simp = [i for i in items if i.title.startswith("【豌豆字幕组】") and "S3]" in i.title]
    season2 = [i for i in items if i.title.startswith("【豌豆字幕組】") and "S3]" not in i.title]
    assert len(trad) >= 9 and season2
    flt = titles.build_filter(trad[0].title)
    assert all(titles.match(flt, i.title) for i in trad)
    assert not any(titles.match(flt, i.title) for i in simp + season2)


def test_built_ani_filter_keeps_the_repost():
    items = feed("ani_taikongchuan")
    flt = titles.build_filter(items[0].title)
    assert {titles.match(flt, i.title)[0] for i in items} == set(range(1, 10))


def test_filter_without_ep_is_refused():
    with pytest.raises(titles.FilterError):
        titles.filter_to_regex("[ANi] 太空船 [1080P]")


def test_v2_and_quality_source():
    assert titles.parse("[LoliHouse] Kusuriya no Hitorigoto - 37v2 [WebRip 1080p HEVC-10bit AAC]").version == 2
    assert titles.quality_source("[ANi] x - 09 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]") == "WEBDL"
    assert titles.quality_source("[LoliHouse] x - 09 [WebRip 1080p HEVC-10bit AAC]") == "WEBRip"
