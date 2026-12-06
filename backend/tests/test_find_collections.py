"""Backfill's search: code reads every whole-season title dmhy gives for one season; the AI only sees what code can't place."""
import asyncio
import hashlib
import re
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.events import hub
from app.main import create_app
from app.models import AnimeAlias, AppSetting
from app.services import catalog, dmhy, finder
from app.services.tvdb import TvdbEpisode
from tests.feed_server import FeedServer, rss
from tests.llm_server import LlmServer, use

TMDB = 220542
SEASON_STARTS = {1: date(2023, 10, 22), 2: date(2025, 1, 10), 3: date(2026, 10, 3)}

MMNC = "【喵萌奶茶屋】★01月新番★[藥師少女的獨語 / 藥屋少女的呢喃 / Kusuriya no Hitorigoto][25-48][1080p][繁日雙語]"
DBD_S2 = "[DBD-Raws][药屋少女的呢喃 第二季/Kusuriya no Hitorigoto S2][01-24TV全集+SP][1080P][BDRip][HEVC-10bit][简繁日双语外挂][FLAC][MKV]"
SAKURA = "[桜都字幕组] 药屋少女的呢喃 第二季 [01-24][1080p][简体内嵌]"
DBD_S1 = "[DBD-Raws][药屋少女的呢喃/Kusuriya no Hitorigoto/薬屋のひとりごと][01-24TV全集+特典映像][1080P][BDRip][HEVC-10bit][简繁日双语外挂][FLAC][MKV]"
LOLI_ALL = "[喵萌奶茶屋&LoliHouse] 药师少女的独语 / 药屋少女的呢喃 / Kusuriya no Hitorigoto [01-24 合集][WebRip 1080p HEVC-10bit AAC][简繁日内封字幕][Fin]"
JIYING = "【極影字幕社】★1月新番 【藥屋少女的呢喃】【Kusuriya no Hitorigoto】【第2季】【全24話】【BIG5】【1080P】【MP4】"
LOLI_HALF = "[LoliHouse] 藥屋少女的呢喃 第二季 [13-24 精校合集][WebRip 1080p HEVC-10bit AAC][簡繁內封字幕]"
NEKO_S3 = "[Nekomoe kissaten&LoliHouse] Kusuriya no Hitorigoto S3 [01-09][WebRip 1080p HEVC-10bit AAC ASSx2]"
REINFORCE = "[ReinForce] 药师少女的独语 / 药屋少女的呢喃 / Kusuriya no Hitorigoto (BDRip 1920x1080 x264 FLAC)"
SINGLES = ["[ANi] 藥屋少女的呢喃 第二季 - 24 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]",
           "[喵萌奶茶屋&LoliHouse] 药师少女的独语 / 药屋少女的呢喃 / Kusuriya no Hitorigoto - 47 [WebRip 1080p HEVC-10bit AAC][简繁日内封字幕]"]
MUSIC = "[Hi-Res][250115]TVアニメ『薬屋のひとりごと 第2期』OP「百花繚亂」[96kHz/24bit][FLAC]药屋少女的呢喃 第二季"
OTHER = "[ANi] 別的動畫 - 全集 [01-12][1080P][CHT]"


def item(title, day, category="動畫"):
    magnet = "magnet:?xt=urn:btih:" + hashlib.sha1(title.encode()).hexdigest()
    return (title, magnet, datetime(*day, 12, tzinfo=timezone.utc), category)


ALL = [item(MMNC, (2025, 7, 12), "季度全集"), item(DBD_S2, (2025, 11, 2), "季度全集"), item(SAKURA, (2025, 7, 6)),
       item(DBD_S1, (2024, 6, 28), "季度全集"), item(LOLI_ALL, (2025, 9, 1)), item(JIYING, (2025, 7, 20)),
       item(LOLI_HALF, (2025, 7, 15)), item(REINFORCE, (2025, 12, 1), "季度全集"),
       item(SINGLES[0], (2025, 6, 20)), item(SINGLES[1], (2025, 6, 21)), item(MUSIC, (2025, 1, 15), "動漫音樂"),
       item(OTHER, (2025, 3, 1))]
SEASON = [i for i in ALL if i[3] == "季度全集"]
ROMAJI = [item(NEKO_S3, (2026, 11, 30)), item(MMNC, (2025, 7, 12), "季度全集")]


@pytest.fixture
def feeds(monkeypatch):
    server = FeedServer()
    monkeypatch.setattr(dmhy, "RSS_BASE", server.url("/rss.xml"))
    path = lambda url: url[len(server.url("")):]  # noqa: E731
    server.feeds[path(dmhy.search_url("藥屋少女的"))] = rss(ALL)
    server.feeds[path(dmhy.search_url("藥屋少女的", sort_id=finder.COLLECTION_SORT))] = rss(SEASON)
    server.feeds[path(dmhy.search_url("Kusuriya no Hitorigoto"))] = rss(ROMAJI)
    server.feeds[path(dmhy.search_url("Kusuriya no Hitorigoto", sort_id=finder.COLLECTION_SORT))] = rss([ROMAJI[1]])
    yield server
    server.close()


@pytest.fixture
def ai(monkeypatch):
    server = LlmServer()
    use(monkeypatch, server)
    yield server
    server.close()


async def yaowu(session) -> tuple:
    anime = await catalog.ensure_anime(session, tmdb_id=TMDB, tvdb_id=None, name_zh="藥屋少女的呢喃", name_original="薬屋のひとりごと",
                                       name_en="The Apothecary Diaries", year=2023)
    session.add(AnimeAlias(anime_id=anime.id, name="Kusuriya no Hitorigoto"))
    seasons = {}
    for n, start in SEASON_STARTS.items():
        seasons[n] = await catalog.ensure_season(
            session, anime, n, [TvdbEpisode(n, e, f"Episode {e}", start + timedelta(weeks=e - 1)) for e in range(1, 25)], mode="manual")
        seasons[n].previous_episode_count = 24 * (n - 1)
    await session.commit()
    return anime, seasons


async def ai_enabled(session, on: bool):
    row = await session.scalar(select(AppSetting))
    row.llm_enabled = on
    await session.commit()


def by_title(rows):
    return {r["title"]: r for r in rows}


async def test_find_collections_reads_titles_by_code_and_without_the_ai_unsure_ones_wait_for_you(session, feeds, ai):
    anime, seasons = await yaowu(session)
    await ai_enabled(session, False)
    steps = []
    r = await finder.find_collections(session, anime, seasons[2], steps.append)
    assert ai.calls == []                                                   # the AI is off: nothing is sent to it
    assert r["ai"] == "off" and r["seasonId"] == seasons[2].id
    assert [(s["keyword"], s["category"]) for s in r["searches"]] == [
        ("藥屋少女的", "all"), ("藥屋少女的", "season"), ("Kusuriya no Hitorigoto", "all"), ("Kusuriya no Hitorigoto", "season")]
    found = by_title(r["candidates"])
    assert [c["title"] for c in r["candidates"]] == [MMNC, DBD_S2, JIYING, LOLI_ALL, SAKURA]
    mmnc = found[MMNC]
    assert (mmnc["range"], mmnc["episodes"], mmnc["decidedBy"], mmnc["reason"]["code"], mmnc["recommended"]) == \
        ([25, 48], [1, 24], "code", "absolute_numbers", True)
    assert mmnc["group"] == {"name": "喵萌奶茶屋", "priority": 3} and mmnc["category"] == "季度全集"
    assert (found[DBD_S2]["reason"]["code"], found[DBD_S2]["episodes"]) == ("season_word", [1, 24])
    assert (found[JIYING]["reason"]["code"], found[JIYING]["range"]) == ("season_word", [1, 24])     # 第2季 and 全24話
    assert (found[LOLI_ALL]["decidedBy"], found[LOLI_ALL]["reason"]) == \
        ("you", {"code": "count_fits_two", "detail": {"count": 24, "a": 1, "b": 2}})
    assert found[SAKURA]["burnedSimplified"] and not found[SAKURA]["recommended"]   # 桜都 is #2 on the list, but burned-in 簡體
    left = {x["title"]: x["reason"] for x in r["left"]}
    assert left[DBD_S1] == {"code": "before_season", "detail": {"date": "2024-06-28", "season": 2}}
    assert left[LOLI_HALF] == {"code": "partial_range", "detail": {"from": 13, "to": 24, "count": 24}}
    assert left[NEKO_S3] == {"code": "season_mismatch", "detail": {"found": 3}}
    assert left[REINFORCE]["code"] == "no_range"
    singles = next(x for x in r["left"] if x["reason"]["code"] == "single_episode")
    assert singles["reason"]["detail"] == {"count": 2} and r["leftTotal"] == 4 + 2
    assert MUSIC not in left and OTHER not in left and r["titles"] == 12 + 4 + 2 + 1   # every search's titles; music and another show left aside
    assert steps[0][0] == {"id": "search", "state": "running", "searches": []}
    assert steps[-1] == [{"id": "search", "state": "done", "searches": r["searches"]}, {"id": "read", "state": "done", "titles": 19, "whole": 9},
                         {"id": "ai", "state": "off", "count": 2}]


async def test_the_ai_places_what_code_cannot_and_says_why(session, feeds, ai):
    anime, seasons = await yaowu(session)

    def reply(body):
        prompt = body["messages"][0]["content"]
        rows = re.findall(r"^(\d+)\. (.+?) \(posted", prompt, re.M)
        return {"titles": [{"n": int(n), "season": 1 if "合集" in t else 2, "confidence": 0.9,
                            "reason": "2025 年 9 月是第一季的重發" if "合集" in t else "BD 是第二季播完後出的"} for n, t in rows]}
    ai.reply = reply
    r = await finder.find_collections(session, anime, seasons[2])
    assert len(ai.calls) == 1 and r["ai"] == "on"                         # one call, only the two titles code can't place
    prompt = ai.calls[0]["messages"][0]["content"]
    assert LOLI_ALL in prompt and REINFORCE in prompt and MMNC not in prompt
    found = by_title(r["candidates"])
    assert (found[REINFORCE]["decidedBy"], found[REINFORCE]["note"], found[REINFORCE]["episodes"]) == ("llm", "BD 是第二季播完後出的", [1, 24])
    left = by_title(r["left"])
    assert (left[LOLI_ALL]["reason"], left[LOLI_ALL]["decidedBy"], left[LOLI_ALL]["note"]) == \
        ({"code": "llm_other_season", "detail": {"season": 1}}, "llm", "2025 年 9 月是第一季的重發")

    ai.answer = 500                                                       # the AI does not answer: code's way again
    r = await finder.find_collections(session, anime, seasons[2])
    assert r["ai"] == "no_answer" and by_title(r["candidates"])[LOLI_ALL]["decidedBy"] == "you"


@pytest.mark.parametrize("title,category,want", [
    # season 1 has 12 episodes in the library even when the stored count before season 2 is 0: 13-24 is season 2's 1-12
    ("【幻櫻字幕組】【更衣人偶墜入愛河/戀上換裝娃娃 Sono Bisque Doll wa Koi wo Suru】【13~24】【BIG5_MP4】【1920X1080】【合集】", "動畫",
     ("candidate", [13, 24], [1, 12], 0.93, "absolute_numbers")),
    ("[芝士动物朋友] 更衣人偶坠入爱河 第二季 / Sono Bisque Doll wa Koi wo Suru Season 2 [13-24][CR-WebRip 1080p HEVC AAC SRT][简繁内封]", "動畫",
     ("candidate", [13, 24], [1, 12], 0.93, "absolute_numbers")),
    # "Season 2 - 24" is one episode, not a pack of 2-24
    ("[ANi]  戀上換裝娃娃 Season 2 - 24 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]", "動畫", ("single",)),
])
def test_a_title_reads_as_the_season_it_holds(title, category, want):
    q = finder.SeasonQuery(name_zh="戀上換裝娃娃", season_number=2, episode_count=12, premiere=date(2025, 7, 6), previous_season_episodes=0)
    got = finder.read_pack(title, category, q, {1: 12, 2: 12}, date(2025, 10, 1))
    assert (got[:4] + (got[4]["code"],) if got[0] == "candidate" else got) == want


@pytest.mark.parametrize("title,category,want", [
    # 24 episodes for a 12-episode season 1: more than one season, so code can't place it
    ("[7³ACG] 恋上换装娃娃/Sono Kisekae Ningyou wa Koi wo suru S01 | 01-24 [简繁字幕] BDrip 1080p x265 OPUS 2.0", "季度全集",
     ("unsure", "more_than_season")),
    ("【c.c動漫】[戀上換裝娃娃][01-24][合集][BIG5][1080P][MP4]", "動畫", ("unsure", "more_than_season")),
    # the range sits next to other brackets: 01-12 all the same; season 2 has 12 too, so it reads as season 1 by having no season
    ("【動漫國字幕組】★01月新番[戀上換裝娃娃 / 更衣人偶墜入愛河][01-12(全集)][1080P][繁體][MP4]", "動畫", ("candidate", "no_season_word")),
    ("[7³ACG] 恋上换装娃娃/更衣人偶坠入爱河/その着せ替え人形は恋をする | 01-12[简繁字幕] BDrip HEVC OPUS", "季度全集", ("candidate", "no_season_word")),
])
def test_season_1_reads_ranges_code_can_and_leaves_more_than_a_season_to_the_ai(title, category, want):
    q = finder.SeasonQuery(name_zh="戀上換裝娃娃", season_number=1, episode_count=12, premiere=date(2022, 1, 9))
    got = finder.read_pack(title, category, q, {1: 12, 2: 12}, date(2022, 8, 1))
    assert (got[0], got[1 if got[0] == "unsure" else 4]["code"]) == want


async def test_the_find_collections_route_answers_the_contract(session, feeds, ai):
    anime, seasons = await yaowu(session)
    events: asyncio.Queue = asyncio.Queue()
    hub._subscribers.add(events)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test", timeout=60) as api:
            r = await api.post(f"/api/seasons/{seasons[2].id}/find-collections")
            assert r.status_code == 200, r.text
            body = r.json()
            assert set(body) == {"seasonId", "searches", "titles", "ai", "candidates", "left", "leftTotal"}
            assert set(body["candidates"][0]) >= {"id", "group", "category", "title", "range", "episodes", "resolution", "subtitles",
                                                  "burnedSimplified", "sizeBytes", "pubDate", "decidedBy", "confidence", "reason",
                                                  "note", "pageUrl", "recommended"}
            sent = []
            while not events.empty():
                e = events.get_nowait()
                if e["type"] == "backfill.step":
                    sent.append(e["payload"])
            assert sent and all(p["seasonId"] == seasons[2].id for p in sent) and sent[-1]["steps"][1]["state"] == "done"
            for path in list(feeds.feeds):
                feeds.status[path] = 503
            r = await api.post(f"/api/seasons/{seasons[2].id}/find-collections")
            assert (r.status_code, r.json()["code"]) == (502, "dmhy_unreachable")
            assert (await api.post("/api/seasons/999999/find-collections")).status_code == 404
    finally:
        hub._subscribers.discard(events)
