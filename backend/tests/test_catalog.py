"""Files already in /media are linked to their episodes: found by the id in the folder's name, never renamed or moved."""
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.models import (Anime, AnimeEpisode, AnimeEpisodeMedia, AnimeSeason, AnimeSeasonRelease, AnimeTvdbSeason, Collection, CollectionFile,
                        StorageOutage)
from app.services import catalog, storage, tvdb
from tests.factories import taikong, weekly

FOLDER = "Reborn as a Space Mercenary - I Woke Up Piloting the Strongest Starship! (2026) [tvdb-459942]"


def put(*parts, size=3):
    path = get_settings().library_dir.joinpath(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


async def by_number(session, season):
    rows = (await session.scalars(select(AnimeEpisode).where(AnimeEpisode.anime_season_id == season.id)
                                  .execution_options(populate_existing=True))).all()
    return {e.episode_number: e for e in rows}


async def release(session, season, ep, title="[ANi] show - 01 [1080P]"):
    rel = AnimeSeasonRelease(anime_season_id=season.id, anime_episode_id=ep.id, release_source_code="rss", title=title,
                             info_hash=f"{ep.id:040x}", magnet_uri="magnet:?xt=urn:btih:x", published_time=func.now())
    session.add(rel)
    await session.flush()
    ep.anime_season_release_id = rel.id
    return rel


@pytest.mark.parametrize("state", ["not_aired", "wanted", "available", "removed", "skipped", "failed"])
async def test_an_episode_with_a_file_is_in_library(session, state):
    anime, season = await taikong(session)
    path = put(FOLDER, "Season 01", "Mercenary - S01E02 - Two WEBDL-1080p.mkv", size=7)
    ep = (await by_number(session, season))[2]
    await release(session, season, ep)
    ep.anime_episode_state_code = state
    session.add(AnimeEpisodeMedia(anime_episode_id=ep.id, source_path="/downloads/x", video_codec="h264", video_bit_depth=8,
                                  media_plan_code="transcode", error_reason_code="convert_failed"))
    await session.flush()
    assert await catalog.look_for_files(session, anime) == [ep.id]
    ep = (await by_number(session, season))[2]
    assert (ep.anime_episode_state_code, ep.file_path, ep.file_size_bytes) == ("in_library", str(path), 7)
    # the page never says this file came from the release it was offered, nor shows what an old download's check found
    assert ep.anime_season_release_id is None
    assert await session.scalar(select(func.count()).select_from(AnimeEpisodeMedia)) == 0


@pytest.mark.parametrize("state", ["queued", "downloading", "checking", "waiting_convert", "converting", "needs_review", "importing"])
async def test_an_episode_on_its_way_is_left_alone(session, state):
    anime, season = await taikong(session)
    put(FOLDER, "Season 01", "Mercenary - S01E02 - Two WEBDL-1080p.mkv")
    (await by_number(session, season))[2].anime_episode_state_code = state
    await session.flush()
    assert await catalog.look_for_files(session, anime) == []
    ep = (await by_number(session, season))[2]
    assert (ep.anime_episode_state_code, ep.file_path) == (state, None)


@pytest.mark.parametrize("backfill", [False, True])
async def test_a_failed_replacement_keeps_its_error_and_waits_for_retry(session, backfill):
    """Override all files, or a re-download, that failed: the old file is still there, and the scan never hides the failure."""
    anime, season = await taikong(session)
    old = put(FOLDER, "Season 01", "Mercenary - S01E02 - Two WEBDL-1080p.mkv")
    ep = (await by_number(session, season))[2]
    rel = await release(session, season, ep, title="[ANi] show [01-12][1080P]")
    ep.anime_episode_state_code, ep.file_path, ep.file_size_bytes = "failed", None if backfill else str(old), 3
    session.add(AnimeEpisodeMedia(anime_episode_id=ep.id, source_path="/downloads/x", video_codec="h264", video_bit_depth=8,
                                  media_plan_code="transcode", error_reason_code="convert_failed"))
    if backfill:
        c = Collection(anime_season_release_id=rel.id, collection_state_code="processing", season_decision_maker_code="you", season_confidence=1)
        session.add(c)
        await session.flush()
        session.add(CollectionFile(collection_id=c.id, file_index=1, path="02.mkv", size_bytes=1, collection_file_role_code="episode",
                                   collection_file_state_code="failed", episode_number=2, anime_episode_id=ep.id))
    await session.flush()
    assert await catalog.look_for_files(session, anime) == []
    ep = (await by_number(session, season))[2]
    assert (ep.anime_episode_state_code, ep.anime_season_release_id) == ("failed", rel.id)
    assert await session.scalar(select(AnimeEpisodeMedia.error_reason_code)) == "convert_failed"
    assert await session.scalar(select(func.count(CollectionFile.anime_episode_id))) == int(backfill)


async def test_the_known_file_stays_when_a_second_one_is_there(session):
    anime, season = await taikong(session)
    known = put(FOLDER, "Season 01", "Mercenary - S01E02 - Two WEBDL-1080p.mkv")
    assert len(await catalog.look_for_files(session, anime)) == 1
    put(FOLDER, "Season 01", "A better copy - S01E02.mkv")
    assert await catalog.look_for_files(session, anime) == []
    assert (await by_number(session, season))[2].file_path == str(known)


async def test_a_folder_with_another_title_but_the_same_id_is_the_shows_folder(session):
    anime, season = await taikong(session)
    path = put("Taikong the Mercenary (2026) [tvdb-459942]", "Season 01", "Taikong - S01E01.mkv")
    assert len(await catalog.look_for_files(session, anime)) == 1
    assert anime.library_folder == str(path.parent.parent)  # so the next download lands beside it, not in a second folder


async def test_its_own_folder_is_kept_and_a_second_one_with_the_same_id_is_read_too(session):
    anime, season = await taikong(session)
    own = put(FOLDER, "Season 01", "Mercenary - S01E01.mkv").parent.parent
    second = put("Another place [tvdb-459942]", "Season 01", "Mercenary - S01E02.mkv")
    assert len(await catalog.look_for_files(session, anime)) == 2
    assert anime.library_folder == str(own) and (await by_number(session, season))[2].file_path == str(second)


@pytest.mark.parametrize(("name", "taken"), [
    ("Reborn as a Space Mercenary - I Woke Up Piloting the Strongest Starship! (2026)", True),
    ("reborn as a space mercenary - i woke up piloting the strongest starship!", True),
    ("Reborn as a Space Mercenary - I Woke Up Piloting the Strongest Starship! (2019)", False),  # another year, another show
    ("Reborn as a Space Mercenary", False),
    ("Reborn as a Space Mercenary - I Woke Up Piloting the Strongest Starship! (2026) [tvdb-1]", False),
])
async def test_a_folder_with_no_id_is_taken_only_for_the_exact_name(session, name, taken):
    anime, season = await taikong(session)
    put(name, "Season 01", "Mercenary - S01E01.mkv")
    assert len(await catalog.look_for_files(session, anime)) == int(taken)
    assert (anime.library_folder == str(get_settings().library_dir / name)) is taken


async def test_a_folder_another_show_has_is_never_taken(session):
    other = str(get_settings().library_dir / "Taikong (2026) [tvdb-459942]")
    session.add(Anime(tmdb_id=1, name_zh="別的", name_original="別の", first_air_year=2020, anime_status_code="ended", library_folder=other))
    anime, season = await taikong(session)
    put("Taikong (2026) [tvdb-459942]", "Season 01", "Taikong - S01E01.mkv")
    assert await catalog.look_for_files(session, anime) == []
    assert anime.library_folder != other


async def test_a_number_counted_from_season_1_is_read_as_the_seasons_own(session):
    anime, _ = await taikong(session)
    season = await catalog.ensure_season(session, anime, 2, weekly(date(2026, 10, 4), 12, season=2))
    season.previous_episode_count = 28
    await session.flush()
    path = put(FOLDER, "Season 02", "[ANi] 太空船 第二季 - 29 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4].mp4")
    assert len(await catalog.look_for_files(session, anime)) == 1
    assert (await by_number(session, season))[1].file_path == str(path)


async def test_a_file_that_says_no_season_follows_the_known_files_beside_it(session):
    anime, season = await taikong(session)
    first = put(FOLDER, "[DBD-Raws][Taikong][01][1080P].mkv")
    assert await catalog.look_for_files(session, anime) == []  # nothing says which season: you pick it on Unmatched folders
    (await by_number(session, season))[1].anime_episode_state_code = "in_library"
    (await by_number(session, season))[1].file_path = str(first)
    await session.flush()
    second = put(FOLDER, "[DBD-Raws][Taikong][02][1080P].mkv")
    assert len(await catalog.look_for_files(session, anime)) == 1
    assert (await by_number(session, season))[2].file_path == str(second)


@pytest.fixture
def thetvdb(monkeypatch):
    site = SimpleNamespace(asked=[], away=False)

    async def series(tvdb_id):
        site.asked.append(tvdb_id)
        if site.away:
            raise tvdb.TvdbError("down")
        return tvdb.TvdbSeries(tvdb_id=tvdb_id, name="x", name_en="x", name_zhtw=None, year=2026, status="continuing",
                               episodes=weekly(date(2025, 1, 5), 12) + weekly(date(2026, 1, 4), 10, season=2))

    monkeypatch.setattr(tvdb, "series", series)
    return site


async def test_a_season_nobody_tracks_is_tracked_in_manual_mode_when_it_has_files(session, thetvdb):
    anime, _ = await taikong(session)
    session.add(AnimeTvdbSeason(anime_id=anime.id, season_number=2, episode_count=10))
    path = put(FOLDER, "Season 02", "Mercenary - S02E03.mkv")
    assert len(await catalog.look_for_files(session, anime)) == 1
    season = await session.scalar(select(AnimeSeason).where(AnimeSeason.anime_id == anime.id, AnimeSeason.season_number == 2))
    eps = await by_number(session, season)
    assert (season.download_mode_code, season.previous_episode_count, len(eps)) == ("manual", 12, 10)
    assert eps[3].file_path == str(path) and eps[3].title == "Episode 3" and eps[1].anime_episode_state_code == "wanted"
    assert await catalog.look_for_files(session, anime) == [] and thetvdb.asked == [459942]  # asked once


async def test_a_season_thetvdb_does_not_list_is_not_asked_for(session, thetvdb):
    anime, _ = await taikong(session)
    put(FOLDER, "Season 09", "Mercenary - S09E01.mkv")
    assert await catalog.look_for_files(session, anime) == [] and thetvdb.asked == []


async def test_thetvdb_away_leaves_the_new_season_for_the_next_look(session, thetvdb):
    thetvdb.away = True
    anime, season = await taikong(session)
    session.add(AnimeTvdbSeason(anime_id=anime.id, season_number=2, episode_count=10))
    put(FOLDER, "Season 02", "Mercenary - S02E03.mkv")
    put(FOLDER, "Season 01", "Mercenary - S01E03.mkv")
    assert await catalog.look_for_files(session, anime) == [(await by_number(session, season))[3].id]
    assert await session.scalar(select(func.count()).select_from(AnimeSeason)) == 1


async def test_media_away_is_raised_and_never_read_as_no_files(session, monkeypatch, tmp_path):
    anime, season = await taikong(session)
    monkeypatch.setattr(get_settings(), "library_dir", tmp_path / "unmounted")
    with pytest.raises(storage.StorageUnreachable):
        await catalog.look_for_files(session, anime)
    assert await session.scalar(select(StorageOutage.storage_code)) == "media"


async def test_a_look_changes_no_file(session):
    anime, _ = await taikong(session)
    put(FOLDER, "Season 01", "Mercenary - S01E02 - Two WEBDL-1080p.mkv")
    put(FOLDER, "Season 01", "[ANi] 太空船 - 03 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4].mp4")
    seen = lambda: sorted((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in get_settings().library_dir.rglob("*"))
    before = seen()
    assert len(await catalog.look_for_files(session, anime)) == 2
    assert seen() == before
