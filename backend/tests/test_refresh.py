"""Shows are fetched again every 12 h: late episode titles reach the database and a TBA file name; the finder of a
tracked season reads the database only."""
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select, update

from app import queue
from app.config import get_settings
from app.main import create_app
from app.models import Anime, AnimeEpisode, AnimeSeason, AnimeSeasonRelease, AnimeTvdbSeason
from app.services import catalog, finder, library, tmdb, tvdb
from tests.factories import ANI_SUFFIX, TAIKONG, taikong, weekly

ORIGINAL = "目覚めたら最強装備と宇宙船持ちだったので、一戸建て目指して傭兵として自由に生きたい"
FOLDER_NAME = "Reborn as a Space Mercenary - I Woke Up Piloting the Strongest Starship! (2026) [tvdb-459942]"
RELEASE = f"[ANi]  {TAIKONG} - 09 {ANI_SUFFIX}"


class Sites:
    """TMDB and TheTVDB as the tests want them, counting calls."""

    def __init__(self):
        self.calls = 0
        self.down = False
        self.name_zh = "太空船傭兵"
        self.status = "continuing"
        self.episodes = weekly(date(2026, 10, 4), 12)
        self.aliases = ["Mezametara Saikyou Soubi to Uchuusen-mochi", "宇宙船持ち"]
        self.alt_titles = ["Reborn as a Space Mercenary", "宇宙船持ち"]

    async def details(self, tmdb_id):
        self.calls += 1
        if self.down:
            raise tmdb.TmdbError("down")
        return tmdb.TmdbShow(tmdb_id=tmdb_id, name_zh=self.name_zh, name_original=ORIGINAL, name_en="Reborn as a Space Mercenary",
                             first_air_year=2026, first_air_date="2026-10-04", overview="新簡介", poster_url=None, animation=True,
                             tvdb_id=459942, alt_titles=self.alt_titles)

    async def series(self, tvdb_id):
        self.calls += 1
        return tvdb.TvdbSeries(tvdb_id=tvdb_id, name=ORIGINAL, name_en="Reborn as a Space Mercenary: I Woke Up Piloting the Strongest Starship!",
                               name_zhtw=None, year=2026, status=self.status, aliases=self.aliases, episodes=self.episodes)


@pytest.fixture
def sites(monkeypatch):
    s = Sites()
    monkeypatch.setattr(tmdb, "details", s.details)
    monkeypatch.setattr(tvdb, "series", s.series)
    return s


@pytest.fixture
def media(tmp_path, monkeypatch):
    root = tmp_path / "media"
    root.mkdir()
    monkeypatch.setattr(get_settings(), "library_dir", root)
    return root


async def tracked(session, title9: str | None = None):
    anime, season = await taikong(session)
    ep9 = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.anime_season_id == season.id, AnimeEpisode.episode_number == 9))
    ep9.title = title9
    await session.commit()
    return anime, season, ep9


async def test_a_title_and_date_that_arrive_later_reach_the_episode_on_the_next_fetch(session, sites):
    anime, season, ep9 = await tracked(session)
    sites.episodes[8].title, sites.episodes[8].air_date = "Sleeping Beauty", date(2026, 12, 7)
    assert await queue.refresh_due_shows() == 1
    await session.refresh(ep9)
    await session.refresh(anime)
    assert (ep9.title, ep9.air_date) == ("Sleeping Beauty", date(2026, 12, 7))
    assert anime.last_fetched_time is not None and anime.overview == "新簡介"
    assert await queue.refresh_due_shows() == 0  # fetched less than 12 h ago


async def test_a_chinese_name_you_set_is_kept_and_one_you_did_not_set_is_refreshed(session, sites):
    anime, _, _ = await tracked(session)
    await queue.refresh_due_shows()
    await session.refresh(anime)
    assert anime.name_zh == "太空船傭兵"
    anime.name_zh, anime.name_zh_set_by_user, anime.last_fetched_time = TAIKONG, True, None
    await session.commit()
    await queue.refresh_due_shows()
    await session.refresh(anime)
    assert anime.name_zh == TAIKONG


async def test_an_ended_show_is_not_fetched_and_a_show_is_due_again_after_12_hours(session, sites):
    anime, _, _ = await tracked(session)
    anime.last_fetched_time = datetime.now(timezone.utc) - timedelta(hours=11)
    await session.commit()
    assert await queue.refresh_due_shows() == 0
    anime.last_fetched_time = datetime.now(timezone.utc) - timedelta(hours=13)
    await session.commit()
    sites.status = "ended"
    assert await queue.refresh_due_shows() == 1
    await session.refresh(anime)
    assert anime.anime_status_code == "ended"
    anime.last_fetched_time = None
    await session.commit()
    calls = sites.calls
    assert await queue.refresh_due_shows() == 0 and sites.calls == calls


async def test_a_site_that_is_down_leaves_the_show_due_for_the_next_hour(session, sites):
    anime, _, _ = await tracked(session)
    sites.down = True
    assert await queue.refresh_due_shows() == 0
    await session.refresh(anime)
    assert anime.last_fetched_time is None


async def test_at_most_20_shows_per_tick(session, sites):
    for n in range(21):
        await catalog.ensure_anime(session, tmdb_id=900000 + n, tvdb_id=None, name_zh=f"番{n}", name_original=f"番{n}",
                                   name_en=f"Show {n}", year=2026)
    await session.commit()
    assert await queue.refresh_due_shows() == 20
    assert await queue.refresh_due_shows() == 1


async def test_other_names_and_earlier_episodes_are_stored_for_the_finder(session, sites):
    anime, _ = await taikong(session)
    sites.episodes = weekly(date(2026, 1, 4), 12, season=1) + weekly(date(2026, 10, 4), 12, season=2)
    season2 = await catalog.ensure_season(session, anime, 2, sites.episodes[12:])
    await session.commit()
    await queue.refresh_due_shows()
    await session.refresh(season2)
    names = set((await session.scalars(select(catalog.AnimeAlias.name).where(catalog.AnimeAlias.anime_id == anime.id))).all())
    assert names == {"Mezametara Saikyou Soubi to Uchuusen-mochi", "宇宙船持ち", "Reborn as a Space Mercenary"}
    assert season2.previous_episode_count == 12
    sites.aliases, anime.last_fetched_time = [], None
    await session.commit()
    await queue.refresh_due_shows()
    names = set((await session.scalars(select(catalog.AnimeAlias.name).where(catalog.AnimeAlias.anime_id == anime.id))).all())
    assert names == {"Reborn as a Space Mercenary", "宇宙船持ち"}


@pytest.fixture
async def api(sites):
    async with queue.proc_app.open_async():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
            yield client


async def test_renaming_a_show_or_tracking_it_under_your_own_name_keeps_that_name(api, session):
    r = await api.post("/api/anime", json={"tmdbId": 283692, "seasonNumber": 1, "mode": "manual", "nameZh": "我的太空船"})
    anime = await session.get(Anime, r.json()["animeId"])
    assert (anime.name_zh, anime.name_zh_set_by_user) == ("我的太空船", True)
    assert anime.last_fetched_time is not None
    anime.name_zh_set_by_user = False
    await session.commit()
    await api.patch(f"/api/anime/{anime.id}", json={"nameZh": "太空船"})
    await session.refresh(anime)
    assert (anime.name_zh, anime.name_zh_set_by_user) == ("太空船", True)


async def test_the_finder_on_a_tracked_season_asks_no_outside_site(api, session, sites, monkeypatch):
    anime, season = await taikong(session)
    await session.commit()
    await queue.refresh_due_shows()
    calls = sites.calls
    seen = {}

    async def find_releases(q, groups, llm):
        seen["q"] = q
        return {"candidates": []}
    monkeypatch.setattr(finder, "find_releases", find_releases)
    r = await api.post("/api/seasons/find-releases", json={"tmdbId": 283692, "tvdbId": 459942, "nameZh": TAIKONG, "seasonNumber": 1})
    assert r.status_code == 200 and sites.calls == calls
    q = seen["q"]
    assert (q.name_zh, q.name_original, q.episode_count, q.premiere, q.previous_season_episodes) == (TAIKONG, ORIGINAL, 12, date(2026, 10, 4), 0)
    assert set(q.aliases) == {"Mezametara Saikyou Soubi to Uchuusen-mochi", "宇宙船持ち", "Reborn as a Space Mercenary"}
    assert q.aired == sum(1 for d in range(12) if date(2026, 10, 4) + timedelta(days=7 * d) <= date.today())
    await api.post("/api/seasons/find-releases", json={"tmdbId": 283692, "nameZh": TAIKONG, "seasonNumber": 2})
    assert sites.calls > calls  # a season not tracked yet still asks online


async def in_library_as_tba(session, media, anime, season, ep9):
    folder = media / FOLDER_NAME
    anime.library_folder = str(folder)
    old = library.episode_path(str(folder), None, 1, [9], [None], library.quality_of(RELEASE), ".mp4")
    old.parent.mkdir(parents=True)
    old.write_bytes(b"x" * 100)
    rel = AnimeSeasonRelease(anime_season_id=season.id, release_source_code="rss", title=RELEASE, info_hash="a" * 40,
                             published_time=datetime.now(timezone.utc))
    session.add(rel)
    await session.flush()
    ep9.anime_season_release_id, ep9.anime_episode_state_code, ep9.file_path, ep9.file_size_bytes = rel.id, "in_library", str(old), 100
    await session.commit()
    return old


async def test_a_tba_file_is_renamed_when_its_title_arrives(session, sites, media):
    anime, season, ep9 = await tracked(session)
    old = await in_library_as_tba(session, media, anime, season, ep9)
    assert old.name == f"{FOLDER_NAME.split(' (')[0]} - S01E09 - TBA WEBDL-1080p.mp4"
    sites.episodes[8].title = "Sleeping Beauty"
    await queue.refresh_due_shows()
    await session.refresh(ep9)
    new = old.with_name(old.name.replace(" - TBA ", " - Sleeping Beauty "))
    assert ep9.file_path == str(new) and new.read_bytes() == b"x" * 100 and not old.exists()


async def test_a_tba_file_is_renamed_also_when_the_shows_english_name_changed(session, sites, media):
    anime, season, ep9 = await tracked(session)
    old = await in_library_as_tba(session, media, anime, season, ep9)
    romaji = old.with_name(f"Mezametara Saikyou Soubi - S01E09 - TBA {library.quality_of(RELEASE)}.mp4")  # named before it had one
    old.rename(romaji)
    ep9.file_path = str(romaji)
    await session.commit()
    sites.episodes[8].title = "Sleeping Beauty"
    await queue.refresh_due_shows()
    await session.refresh(ep9)
    assert ep9.file_path == str(old.with_name(old.name.replace(" - TBA ", " - Sleeping Beauty "))) and not romaji.exists()


async def test_a_file_the_app_did_not_name_is_left_alone(session, sites, media):
    anime, season, ep9 = await tracked(session)
    old = await in_library_as_tba(session, media, anime, season, ep9)
    sonarr = old.with_name("Space Mercenary S01E09.mp4")
    old.rename(sonarr)
    ep9.file_path = str(sonarr)
    await session.commit()
    sites.episodes[8].title = "Sleeping Beauty"
    await queue.refresh_due_shows()
    await session.refresh(ep9)
    assert ep9.title == "Sleeping Beauty" and ep9.file_path == str(sonarr) and sonarr.exists()


async def test_no_rename_while_the_library_is_away(session, sites, media, monkeypatch, tmp_path):
    anime, season, ep9 = await tracked(session)
    old = await in_library_as_tba(session, media, anime, season, ep9)
    monkeypatch.setattr(get_settings(), "library_dir", tmp_path / "unmounted")
    sites.episodes[8].title = "Sleeping Beauty"
    await queue.refresh_due_shows()
    await session.refresh(ep9)
    assert ep9.title == "Sleeping Beauty" and ep9.file_path == str(old) and old.exists()


async def test_a_new_name_already_taken_is_not_overwritten(session, sites, media):
    anime, season, ep9 = await tracked(session)
    old = await in_library_as_tba(session, media, anime, season, ep9)
    taken = old.with_name(old.name.replace(" - TBA ", " - Sleeping Beauty "))
    taken.write_bytes(b"other")
    sites.episodes[8].title = "Sleeping Beauty"
    await queue.refresh_due_shows()
    await session.refresh(ep9)
    assert ep9.file_path == str(old) and old.exists() and taken.read_bytes() == b"other"


async def test_a_failed_fetch_logs_the_status_but_never_the_key(session, sites, monkeypatch, caplog):
    await tracked(session)
    request = httpx.Request("GET", "https://api.themoviedb.org/3/tv/283692?api_key=SECRETKEY123&language=zh-TW")
    cause = httpx.HTTPStatusError(f"Client error '404 Not Found' for url '{request.url}'", request=request,
                                  response=httpx.Response(404, request=request))

    async def details(tmdb_id):
        raise tmdb.TmdbError(str(cause)) from cause
    monkeypatch.setattr(tmdb, "details", details)
    assert await queue.refresh_due_shows() == 0
    assert "SECRETKEY123" not in caplog.text and "404" in caplog.text


async def tvdb_seasons(session, anime_id):
    return (await session.execute(select(AnimeTvdbSeason.season_number, AnimeTvdbSeason.episode_count, AnimeTvdbSeason.first_air_date)
                                  .where(AnimeTvdbSeason.anime_id == anime_id).order_by(AnimeTvdbSeason.season_number))).all()


async def test_refresh_saves_every_tvdb_season_and_drops_one_tvdb_no_longer_lists(session, sites):
    anime, _ = await taikong(session)
    sites.episodes = weekly(date(2024, 1, 4), 12, season=1) + weekly(date(2026, 10, 4), 13, season=2) + [
        tvdb.TvdbEpisode(season=3, number=1, title=None, air_date=None), tvdb.TvdbEpisode(season=0, number=1, title="OVA", air_date=None)]
    await session.commit()
    assert await queue.refresh_due_shows() == 1
    assert await tvdb_seasons(session, anime.id) == [(1, 12, date(2024, 1, 4)), (2, 13, date(2026, 10, 4)), (3, 1, None)]
    sites.episodes = sites.episodes[:25]
    await session.execute(update(Anime).where(Anime.id == anime.id).values(last_fetched_time=None))
    await session.commit()
    assert await queue.refresh_due_shows() == 1
    assert await tvdb_seasons(session, anime.id) == [(1, 12, date(2024, 1, 4)), (2, 13, date(2026, 10, 4))]


async def test_an_ended_show_with_no_seasons_saved_is_fetched_once_for_its_season_list(session, sites):
    anime, _, _ = await tracked(session)
    await session.execute(update(Anime).where(Anime.id == anime.id).values(anime_status_code="ended"))
    await session.commit()
    sites.status = "ended"
    assert await queue.refresh_due_shows() == 1
    assert await tvdb_seasons(session, anime.id) == [(1, 12, date(2026, 10, 4))]
    stale = datetime.now(timezone.utc) - timedelta(hours=13)
    await session.execute(update(Anime).where(Anime.id == anime.id).values(last_fetched_time=stale))
    await session.commit()
    assert await queue.refresh_due_shows() == 0
