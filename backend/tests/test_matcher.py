from pathlib import Path

from sqlalchemy import select

from app.models import AnimeEpisode, AnimeSeasonLink, AnimeSeasonRelease, Subgroup
from app.services import dmhy, matcher, subgroups, titles
from tests.factories import ANI_SUFFIX, TAIKONG, taikong

FEEDS = Path(__file__).parent / "data" / "feeds"


def items(name, prefix=None):
    out = dmhy.parse_feed((FEEDS / f"{name}.xml").read_text())
    return [i for i in out if prefix is None or titles.strip_repost(i.title).startswith(prefix)]


async def add_link(session, season, position, keyword, flt, group_name=None):
    g = await session.scalar(select(Subgroup).where(Subgroup.name == group_name)) if group_name else None
    link = AnimeSeasonLink(anime_season_id=season.id, position=position, url=dmhy.search_url(keyword), keyword=keyword,
                           episode_filter=flt, subgroup_id=g.id if g else None)
    session.add(link)
    await session.flush()
    return link


async def episodes(session, season):
    return {e.episode_number: e for e in (await session.scalars(select(AnimeEpisode).where(AnimeEpisode.anime_season_id == season.id))).all()}


async def two_links(session):
    anime, season = await taikong(session)
    ani = await add_link(session, season, 1, "ani 太空船", f"{TAIKONG} - :ep: {ANI_SUFFIX}", "ANi")
    loli_items = items("taikongchuan", "[LoliHouse]")
    loli = await add_link(session, season, 2, "LoliHouse 太空船", titles.build_filter(loli_items[0].title), "LoliHouse")
    await matcher.store_items(session, ani, items("ani_taikongchuan"))
    await matcher.store_items(session, loli, loli_items)
    return season, ani, loli


async def test_first_link_wins_and_auto_queues(session):
    season, ani, loli = await two_links(session)
    queued = await matcher.choose_releases(session, season)
    eps = await episodes(session, season)
    assert len(queued) == 9
    for n in range(1, 10):
        rel = await session.get(AnimeSeasonRelease, eps[n].anime_season_release_id)
        assert rel.anime_season_link_id == ani.id, n
        assert eps[n].anime_episode_state_code == "queued"
    assert eps[10].anime_season_release_id is None


async def test_reordering_links_never_changes_an_episode_that_has_a_release(session):
    season, ani, loli = await two_links(session)
    await matcher.choose_releases(session, season)
    before = {n: e.anime_season_release_id for n, e in (await episodes(session, season)).items()}
    ani.position, loli.position = 2, 1
    await matcher.store_items(session, loli, items("taikongchuan", "[LoliHouse]"))
    assert await matcher.choose_releases(session, season) == []
    after = {n: e.anime_season_release_id for n, e in (await episodes(session, season)).items()}
    assert before == after


async def test_removed_episode_stays_removed_after_a_new_fetch(session):
    season, ani, _ = await two_links(session)
    eps = await episodes(session, season)
    eps[3].anime_episode_state_code = "removed"
    await session.flush()
    await matcher.store_items(session, ani, items("ani_taikongchuan"))
    await matcher.choose_releases(session, season)
    eps = await episodes(session, season)
    assert eps[3].anime_episode_state_code == "removed" and eps[3].anime_season_release_id is None


async def test_manual_mode_marks_available_and_switching_to_auto_queues(session):
    anime, season = await taikong(session, mode="manual")
    ani = await add_link(session, season, 1, "ani 太空船", f"{TAIKONG} - :ep: {ANI_SUFFIX}", "ANi")
    await matcher.store_items(session, ani, items("ani_taikongchuan"))
    assert await matcher.choose_releases(session, season) == []
    eps = await episodes(session, season)
    assert {eps[n].anime_episode_state_code for n in range(1, 10)} == {"available"}
    assert len(await matcher.set_mode(session, season, "auto")) == 9


async def test_repost_is_the_release_of_episode_2(session):
    season, ani, _ = await two_links(session)
    await matcher.choose_releases(session, season)
    eps = await episodes(session, season)
    from app.models import AnimeSeasonRelease
    rel = await session.get(AnimeSeasonRelease, eps[2].anime_season_release_id)
    assert rel.title.startswith("[搬運][ANi]")


async def test_a_group_not_on_the_list_is_learned_once(session):
    title = "[Yuuki] 一觉醒来就有了最强装备跟太空船 / Saikyou Soubi - 08 HEVC 1080P 简繁日三语 MKV"
    g = await subgroups.learn(session, title)
    assert (g.name, g.subgroup_source_code, g.position) == ("Yuuki", "learned", 10)
    assert await subgroups.learn(session, title) is None
    groups = await subgroups.ordered(session)
    assert subgroups.find(groups, title).name == "Yuuki"
    assert subgroups.find(groups, "[搬運][ANi] x - 02 [1080P]").name == "ANi"
