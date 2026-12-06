import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import AnimeSeason, AnimeSeasonLink, AnimeSeasonRelease
from app.services import llm, matcher, settings_row, subgroups
from app.services.dmhy import FeedItem
from tests import factories
from tests import llm_server
from tests.llm_server import LlmServer

ADWEB = ["Kyouran Reijou Nia Liston S01E09 1080p WEB-DL AAC H264-ADWeb",
         "Kyouran Reijou Nia Liston S01E08 1080p WEB-DL AAC H264-ADWeb"]


@pytest.fixture
def ai(monkeypatch):
    s = LlmServer()
    llm_server.use(monkeypatch, s)
    yield s
    s.close()


async def test_the_ai_names_the_group_of_titles_without_brackets(ai):
    ai.reply = {"name": "ADWeb", "confidence": 0.85, "reason": "標題結尾的「-ADWeb」是發布組名"}
    assert await llm.subgroup_name(ADWEB) == llm.GroupGuess("ADWeb", 0.85, "標題結尾的「-ADWeb」是發布組名")
    assert len(ai.calls) == 1 and all(t in ai.calls[0]["messages"][0]["content"] for t in ADWEB)


async def test_an_ai_name_that_is_in_no_title_is_dropped(ai):
    ai.reply = {"name": "LoliHouse", "confidence": 0.9, "reason": "常見的發布組"}
    assert await llm.subgroup_name(ADWEB) is None


async def test_a_silent_ai_gives_no_name(ai):
    ai.answer = 500
    assert await llm.subgroup_name(ADWEB) is None


# --- a link's group: link 14 of anime 243 on the server, its real titles (2026-12-06) ---------------------------------

NIA = "亂世千金倪亞·利斯頓轉生為嬌弱千金的弒神武人華麗無雙錄 / Kyouran Reijou Nia Liston / 凶乱令嬢ニア・リストン"
NIA_SC = "乱世千金倪亚·利斯顿转生为娇弱千金的弑神武人华丽无双录"
NIA_FILTER = f"{NIA} - :ep: -:*:繁日內嵌"
MULTI_FILTER = "亂世千金倪亞．利斯頓「凶乱令嬢ニア・リストン」Nia Liston The Merciless Maiden S01E:ep: 1080p 多國字幕"
ADWEB_FILTER = "Kyouran Reijou Nia Liston S01E:ep: 1080p WEB-DL AAC H264-ADWeb"


def link_14_titles(ep: int) -> list[str]:
    n = f"{ep:02d}"
    return [f"[三明治摆烂组&LoliHouse] {NIA_SC} / Kyouran Reijou Nia Liston - {n} [WebRip 1080p HEVC-10bit AAC][简繁日内封字幕]",
            f"[三明治摆烂组] {NIA} - {n} - [繁日內嵌][WebRip AVC 8bit 1080P]",
            f"[三明治摆烂组] {NIA_SC} / Kyouran Reijou Nia Liston / 凶乱令嬢ニア・リストン - {n} - [简日内嵌][WebRip AVC 8bit 1080P]",
            f"亂世千金倪亞．利斯頓「凶乱令嬢ニア・リストン」Nia Liston The Merciless Maiden S01E{n} 1080p 多國字幕",
            f"[ANi]  亂世千金倪亞．利斯頓轉生為嬌弱千金的弒神武人華麗無雙錄 - {n} [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]",
            f"Kyouran Reijou Nia Liston S01E{n} 1080p WEB-DL AAC H264-ADWeb"]


async def a_link(session, episode_filter: str, position: int = 1, titles_of=link_14_titles):
    """A link of the season saved with no group, its feed stored the way a fetch stores it (episodes 7-9, 9 newest)."""
    _, season = await (factories.taikong(session) if position == 1 else _season(session))
    link = AnimeSeasonLink(anime_season_id=season.id, position=position, url=f"https://share.dmhy.org/topics/rss/rss.xml?keyword={position}",
                           keyword="利斯頓", subgroup_id=None, episode_filter=episode_filter)
    session.add(link)
    await session.flush()
    start = datetime(2026, 11, 24, 13, tzinfo=timezone.utc)
    items = [FeedItem(title=t, info_hash=hashlib.sha1(f"{position}{t}".encode()).hexdigest(), magnet="magnet:?xt=urn:btih:x",
                      published=start + timedelta(days=7 * (ep - 7), minutes=i), size_bytes=None, link="")
             for ep in (7, 8, 9) for i, t in enumerate(titles_of(ep))]
    await matcher.store_items(session, link, items)
    return link


async def _season(session):
    season = await session.scalar(select(AnimeSeason))
    return None, season


async def test_code_reads_the_group_from_the_links_matched_titles(session, ai):
    link = await a_link(session, NIA_FILTER)
    found = await subgroups.recognize(session, link)
    assert found["guess"] == {"name": "三明治摆烂组", "pattern": r"^[【\[]三明治摆烂组[】\]]", "language": "繁日內嵌",
                              "sample": f"[三明治摆烂组] {NIA} - 09 - [繁日內嵌][WebRip AVC 8bit 1080P]",
                              "decidedBy": "code", "confidence": 1.0, "reason": ""}
    assert (found["titles"], found["fromAll"], found["listSize"], found["ai"], found["onList"]) == (3, False, 9, "not_asked", None)
    assert ai.calls == []


async def test_a_group_already_on_the_list_is_found(session):
    await subgroups.learn(session, "[今晚月色真美] 某部動畫 - 01 [1080P]")
    learned = await subgroups.learn(session, f"[三明治摆烂组] {NIA} - 09 - [繁日內嵌][WebRip AVC 8bit 1080P]")
    link = await a_link(session, NIA_FILTER)
    found = await subgroups.recognize(session, link)
    assert found["onList"] == {"id": learned.id, "position": 11, "name": "三明治摆烂组", "source": "learned"}


async def test_titles_without_a_group_ask_the_ai_once(session, ai):
    ai.reply = {"name": "ADWeb", "confidence": 0.85, "reason": "標題結尾的「-ADWeb」是發布組名"}
    link = await a_link(session, ADWEB_FILTER)
    found = await subgroups.recognize(session, link)
    assert len(ai.calls) == 1 and found["ai"] == "answered"
    assert found["guess"] == {"name": "ADWeb", "pattern": "ADWeb", "language": "",
                              "sample": "Kyouran Reijou Nia Liston S01E09 1080p WEB-DL AAC H264-ADWeb",
                              "decidedBy": "llm", "confidence": 0.85, "reason": "標題結尾的「-ADWeb」是發布組名"}


async def test_with_the_ai_off_you_type_the_name(session, ai):
    row = await settings_row.load(session)
    row.llm_enabled = False
    link = await a_link(session, MULTI_FILTER)
    found = await subgroups.recognize(session, link)
    assert ai.calls == [] and found["ai"] == "off" and found["onList"] is None
    assert (found["guess"]["decidedBy"], found["guess"]["name"], found["guess"]["pattern"]) == ("you", "", "")
    assert found["guess"]["sample"] == "亂世千金倪亞．利斯頓「凶乱令嬢ニア・リストン」Nia Liston The Merciless Maiden S01E09 1080p 多國字幕"


async def test_a_link_with_no_titles_waits_for_you_without_asking(session, ai):
    link = await a_link(session, NIA_FILTER, titles_of=lambda ep: [])
    found = await subgroups.recognize(session, link)
    assert ai.calls == [] and (found["titles"], found["fromAll"], found["ai"]) == (0, False, "not_asked")
    assert (found["guess"]["decidedBy"], found["guess"]["sample"]) == ("you", "")


async def test_attaching_a_group_fills_the_links_releases_it_matches(session):
    link = await a_link(session, NIA_FILTER)
    other = await a_link(session, NIA_FILTER, position=2)
    group = await subgroups.add(session, name="三明治摆烂组", pattern=subgroups.pattern_for("三明治摆烂组"), team_id=None,
                                language="繁日內嵌", sample=None)
    await subgroups.attach(session, link, group)
    rows = (await session.execute(select(AnimeSeasonRelease.anime_season_link_id, AnimeSeasonRelease.title, AnimeSeasonRelease.subgroup_id)
                                  .where(AnimeSeasonRelease.title.like("%09%")))).all()
    got = {(link_id, title): group_id for link_id, title, group_id in rows}
    lolihouse, traditional, simplified, multi, ani, _ = link_14_titles(9)
    assert link.subgroup_id == group.id and group.position == 10 and group.subgroup_source_code == "manual"
    assert got[(link.id, traditional)] == group.id and got[(link.id, simplified)] == group.id
    assert got[(link.id, lolihouse)] == 4 and got[(link.id, ani)] == 1 and got[(link.id, multi)] is None
    assert got[(other.id, traditional)] is None
