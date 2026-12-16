from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.config import get_settings
from app.models import AnimeEpisode, AnimeSeasonLink, AnimeSeasonRelease, Collection, CollectionFile, Subgroup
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


async def test_a_removed_episode_without_a_release_gets_one_and_downloads_again_in_auto(session):
    season, ani, _ = await two_links(session)
    eps = await episodes(session, season)
    eps[3].anime_episode_state_code = "removed"
    await session.flush()
    queued = await matcher.choose_releases(session, season)
    rel = await session.get(AnimeSeasonRelease, eps[3].anime_season_release_id)
    assert eps[3].id in queued and eps[3].anime_episode_state_code == "queued" and rel.anime_season_link_id == ani.id


async def test_a_removed_episode_that_kept_its_release_downloads_it_again_in_auto(session):
    season, _, _ = await two_links(session)
    await matcher.choose_releases(session, season)
    eps = await episodes(session, season)
    kept = eps[3].anime_season_release_id
    eps[3].anime_episode_state_code = "removed"
    await session.flush()
    assert await matcher.choose_releases(session, season) == [eps[3].id]
    assert eps[3].anime_episode_state_code == "queued" and eps[3].anime_season_release_id == kept


async def test_a_removed_episode_is_offered_again_in_manual(session):
    anime, season = await taikong(session, mode="manual")
    ani = await add_link(session, season, 1, "ani 太空船", f"{TAIKONG} - :ep: {ANI_SUFFIX}", "ANi")
    await matcher.store_items(session, ani, items("ani_taikongchuan"))
    await matcher.choose_releases(session, season)
    eps = await episodes(session, season)
    eps[3].anime_episode_state_code = "removed"                                  # kept its release
    eps[4].anime_episode_state_code, eps[4].anime_season_release_id = "removed", None  # like a Sonarr file you deleted
    await session.flush()
    assert await matcher.choose_releases(session, season) == []
    assert eps[3].anime_episode_state_code == eps[4].anime_episode_state_code == "available"
    assert eps[4].anime_season_release_id is not None


async def test_a_removed_episode_a_collection_brought_leaves_it_when_it_gets_a_release(session):
    season, _, _ = await two_links(session)
    eps = await episodes(session, season)
    pack = AnimeSeasonRelease(anime_season_id=season.id, release_source_code="collection", title=f"[ANi] {TAIKONG} 01-12",
                              info_hash="ab" * 20, magnet_uri="magnet:?xt=urn:btih:" + "ab" * 20, published_time=datetime.now(UTC))
    session.add(pack)
    await session.flush()
    c = Collection(anime_season_release_id=pack.id, collection_state_code="done", season_decision_maker_code="code", season_confidence=1)
    session.add(c)
    await session.flush()
    f = CollectionFile(collection_id=c.id, file_index=2, path="03.mkv", size_bytes=1, collection_file_role_code="episode",
                       episode_number=3, collection_file_state_code="in_library", anime_episode_id=eps[3].id)
    session.add(f)
    eps[3].anime_episode_state_code = "removed"
    await session.flush()
    assert eps[3].id in await matcher.choose_releases(session, season)
    await session.refresh(f)
    assert f.anime_episode_id is None  # the check then reads the new download, not the pack's file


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


def put(season_folder, *names):
    for name in names:
        path = get_settings().library_dir / "Reborn as a Space Mercenary (2026) [tvdb-459942]" / season_folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


async def test_an_episode_whose_file_is_in_media_is_never_queued(session):
    season, _, _ = await two_links(session)
    put("Season 01", *(f"Mercenary - S01E{n:02d} - x.mkv" for n in range(1, 7)))
    queued = await matcher.choose_releases(session, season)
    eps = await episodes(session, season)
    assert sorted(queued) == sorted(eps[n].id for n in (7, 8, 9))
    assert {eps[n].anime_episode_state_code for n in range(1, 7)} == {"in_library"}
    assert all(eps[n].anime_season_release_id is None for n in range(1, 7))


async def test_nothing_is_queued_while_media_is_away_and_the_next_check_does_it(session, monkeypatch, tmp_path):
    season, _, _ = await two_links(session)
    put("Season 01", "Mercenary - S01E01 - x.mkv")
    with monkeypatch.context() as away:
        away.setattr(get_settings(), "library_dir", tmp_path / "unmounted")
        assert await matcher.choose_releases(session, season) == []
        assert {e.anime_episode_state_code for e in (await episodes(session, season)).values()} == {"wanted", "not_aired"}
    assert len(await matcher.choose_releases(session, season)) == 8
