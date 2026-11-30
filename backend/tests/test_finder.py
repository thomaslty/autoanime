import pytest

from app.services import finder, subgroups, titles

pytestmark = pytest.mark.network


async def run(session, tmdb_id, season, llm_on=True, **kw):
    q = await finder.season_query(tmdb_id, season, **kw)
    return q, await finder.find_releases(q, await subgroups.ordered(session), llm_on)


async def test_taikongchuan_recommends_ani_and_keeps_the_repost(session):
    q, r = await run(session, 283692, 1)
    best = r["candidates"][0]
    assert r["recommendedId"] == best["id"] and best["group"]["name"] == "ANi"
    assert any(len(k["text"]) <= 5 for k in r["keywords"])                     # a short part of the name
    assert best["link"]["keyword"].startswith("ANi ") and best["link"]["teamId"] is None
    matched = {p["episode"] for p in best["preview"] if p["matched"]}
    assert set(range(1, 10)) <= matched
    assert any(p["repost"] and p["episode"] == 2 for p in best["preview"])


async def test_yaowu_season_3_has_no_ani_so_the_next_group_on_the_list_wins(session):
    q, r = await run(session, 220542, 3)
    best = r["candidates"][0]
    assert best["group"]["name"] not in ("ANi",) and best["group"]["teamId"]
    assert best["link"]["teamId"] == best["group"]["teamId"]
    codes = {x["reason"]["code"] for x in r["rejected"]}
    assert {"season_mismatch", "is_pack"} <= codes
    assert r["offsetSuggested"] == 48


async def test_moving_a_group_up_changes_the_recommendation(session, db):
    db.execute("UPDATE subgroup SET position = 0 WHERE name = 'LoliHouse'")
    q, r = await run(session, 220542, 3)
    assert r["candidates"][0]["group"]["name"] == "LoliHouse"


async def test_frieren_season_2_suggests_offset_28_and_ep_29_is_episode_1(session):
    q, r = await run(session, 209867, 2)
    best = r["candidates"][0]
    assert best["group"]["name"] == "ANi" and r["offsetSuggested"] == 28
    assert titles.match(best["filter"], "[ANi] Sousou no Frieren S02 /  葬送的芙莉蓮 第二季 - 29 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]", 28) == (29, 1)


async def test_romaji_only_titles_go_to_the_llm_with_a_reason_and_to_you_without_it(session):
    q, with_llm = await run(session, 220542, 3)
    judged = [c for c in with_llm["candidates"] if c["checks"]["name"] == "romaji_only"]
    assert judged and all(c["decidedBy"] in ("llm", "you") for c in judged)
    assert any(c["decidedBy"] == "llm" and c.get("llmNote") for c in judged)
    assert with_llm["llmUsed"]
    _, without = await run(session, 220542, 3, llm_on=False)
    assert all(c["decidedBy"] == "you" for c in without["candidates"] if c["checks"]["name"] == "romaji_only")
    assert not without["llmUsed"]
