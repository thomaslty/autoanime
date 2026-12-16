"""The Schedule page's season list lives in the database: fetched once, again after 6 h while the season runs, and still
shown when Bangumi is down; when bgm.tv does not answer, bangumi-data, acgsecrets or syoboi fill the page, each in its
own tables, and each field of a tile comes from the highest site that has it."""
from datetime import date

import httpx
import pytest

from app import queue
from app.config import get_settings
from app.main import create_app
from app.services import bangumi, tmdb, tvdb
from tests.factories import weekly

NOW_KEY = bangumi.season_key(date.today())
KEY = "2026-10"  # the season the saved site pages are from
BACKUPS = {"bangumi_data", "acgsecrets", "syoboi"}


def entry(bangumi_id: int, name: str, cover: str | None = None) -> bangumi.WallEntry:
    return bangumi.WallEntry(bangumi_id=bangumi_id, name_zh=name, name_ja=name, weekday=1, premiere="2026-10-05",
                             cover_path=cover, score=6.1)


class FakeBangumi:
    def __init__(self, entries):
        self.entries, self.calls, self.down = entries, [], False

    async def season_entries(self, key, today):
        self.calls.append(key)
        if self.down:
            raise bangumi.BangumiError("down")
        return list(self.entries)


@pytest.fixture
def fake(monkeypatch, sites):
    sites.down |= BACKUPS  # only bgm.tv, played by FakeBangumi
    f = FakeBangumi([entry(418229, "魔法少女育成計劃 restart", "cover/l/52/fe/418229_gcFij.jpg"), entry(390200, "列女戰紀：女媧石記")])
    monkeypatch.setattr(bangumi, "season_entries", f.season_entries)
    return f


@pytest.fixture
async def api():
    async with queue.proc_app.open_async():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
            yield client


def age(db, key: str, interval: str, table: str = "bangumi_season"):
    year, month = key.split("-")
    db.execute(f"UPDATE {table} SET updated_time = now() - interval '{interval}' WHERE year = {int(year)} AND month = {int(month)}")


async def test_the_season_list_is_stored_and_a_second_view_within_6_hours_asks_bangumi_nothing(api, fake, db):
    first = (await api.get(f"/api/schedule/{NOW_KEY}")).json()
    again = (await api.get(f"/api/schedule/{NOW_KEY}")).json()
    assert fake.calls == [NOW_KEY]
    assert [e["bangumiId"] for e in again["entries"]] == [418229, 390200] == [e["bangumiId"] for e in first["entries"]]
    assert again["entries"][0]["posterUrl"] == "/api/images/bangumi/cover/l/52/fe/418229_gcFij.jpg"
    assert again["entries"][0]["score"] == 6.1 and again["entries"][0]["premiere"] == "2026-10-05"
    assert db.execute("SELECT count(*) FROM bangumi_subject").fetchone()[0] == 2


async def test_bangumi_down_still_shows_the_stored_list(api, fake, db):
    await api.get(f"/api/schedule/{NOW_KEY}")
    age(db, NOW_KEY, "7 hours")
    fake.down = True
    r = await api.get(f"/api/schedule/{NOW_KEY}")
    assert r.status_code == 200 and len(r.json()["entries"]) == 2 and len(fake.calls) == 2


async def test_bangumi_down_with_nothing_stored_says_so(api, fake):
    fake.down = True
    r = await api.get(f"/api/schedule/{NOW_KEY}")
    assert r.status_code == 502 and r.json()["code"] == "schedule_unreachable"


async def test_a_stale_season_is_fetched_again_and_a_show_gone_from_it_leaves_the_page(api, fake, db):
    await api.get(f"/api/schedule/{NOW_KEY}")
    age(db, NOW_KEY, "7 hours")
    fake.entries = [entry(390200, "列女戰紀：女媧石記"), entry(511936, "新番")]
    r = (await api.get(f"/api/schedule/{NOW_KEY}")).json()
    assert [e["bangumiId"] for e in r["entries"]] == [390200, 511936]
    assert db.execute("SELECT count(*) FROM bangumi_subject").fetchone()[0] == 3


async def test_a_past_season_is_fetched_once_after_it_ended_and_then_never(api, fake, db):
    await api.get("/api/schedule/2026-04")
    age(db, "2026-04", "200 days")
    await api.get("/api/schedule/2026-04")
    await api.get("/api/schedule/2026-04")
    assert fake.calls == ["2026-04", "2026-04"]


async def test_a_key_that_is_not_a_season_start_is_404(api, fake):
    assert (await api.get("/api/schedule/2026-05")).status_code == 404
    assert fake.calls == []


async def test_match_reads_the_stored_show(api, fake, monkeypatch):
    async def search(q):
        return []
    monkeypatch.setattr(tmdb, "search", search)
    assert (await api.post("/api/schedule/entries/418229/match")).status_code == 404
    await api.get(f"/api/schedule/{NOW_KEY}")
    r = await api.post("/api/schedule/entries/418229/match")
    assert r.status_code == 200 and r.json()["entry"]["nameZh"] == "魔法少女育成計劃 restart"


def count(db, table: str) -> int:
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


async def wall(api) -> dict:
    r = await api.get(f"/api/schedule/{KEY}")
    assert r.status_code == 200, r.text
    return {e["bangumiId"]: e for e in r.json()["entries"]}


def ids(entries: dict) -> list[int]:
    return list(entries)


HISTORY = ("INSERT INTO bangumi_subject (id, name_zh, name_ja, air_weekday, premiere_date) VALUES "
           "(568244, '藥屋少女的呢喃 第三季', '薬屋のひとりごと 第3期', 5, '2026-10-02'), "
           "(622288, 'FX戰士久留美', 'FX戦士くるみちゃん', 3, '2026-10-01')")


async def test_case_1_bgm_tv_answers_and_the_page_is_its_list(api, sites, db):
    sites.mysql.clear()
    assert ids(await wall(api)) == [418229, 568244, 733809]
    assert count(db, "bangumi_subject") == 3 and sites.hits("bangumi_data") == 0


async def test_case_2_bgm_tv_down_and_bangumi_data_fills_the_page(api, sites, db):
    entries = await wall(api)
    assert ids(entries) == [568244, 636023, 412008, 661692]
    assert entries[568244]["nameZh"] == "藥師少女的獨語 第三季" and entries[568244]["weekday"] == 5
    assert count(db, "bangumi_subject") == 0 and sites.hits("acgsecrets") == 0


async def test_case_3_only_acgsecrets_answers_with_its_covers(api, sites, db):
    sites.down |= {"bangumi_data"}
    entries = await wall(api)
    assert ids(entries) == [568244, 554779, 412008]  # Dreamland has no Bangumi id: saved, not shown
    assert entries[568244]["posterUrl"].startswith("/api/images/acgsecrets/img/af/")
    assert count(db, "acgsecrets_anime") == 4 and sites.hits("syoboi") == 0


async def test_case_4_only_syoboi_answers_and_the_history_names_its_titles(api, sites, db):
    sites.down |= {"bangumi_data", "acgsecrets"}
    db.execute(HISTORY)
    entries = await wall(api)
    assert [(i, e["nameZh"]) for i, e in entries.items()] == [(568244, "藥屋少女的呢喃 第三季"), (622288, "FX戰士久留美")]
    assert count(db, "syoboi_title") == 3


async def test_yesterdays_acgsecrets_list_stays_when_bgm_tv_comes_back(api, sites, db):
    sites.down |= {"bangumi_data"}
    await wall(api)
    sites.mysql.clear()
    age(db, KEY, "7 hours", "acgsecrets_season")
    entries = await wall(api)  # case 5: bgm.tv's list is missing, so it is synced, and answers
    assert ids(entries) == [418229, 568244, 733809, 554779, 412008]
    assert entries[568244]["nameZh"] == "藥屋少女的呢喃 第三季"
    assert sites.hits("acgsecrets") == 1
    assert db.execute("SELECT name_zh FROM acgsecrets_anime WHERE id = 2279").fetchone()[0] == "藥師少女的獨語 第三季 前半"


async def test_todays_bangumi_data_never_changes_yesterdays_bgm_tv_list(api, sites, db):
    sites.mysql.clear()
    await wall(api)
    sites.mysql.add("bgm_tv")
    age(db, KEY, "7 hours")
    entries = await wall(api)  # case 6: bgm.tv's list is old and bgm.tv is down; bangumi-data answers
    assert ids(entries) == [418229, 568244, 733809, 636023, 412008, 661692]
    assert entries[568244]["nameZh"] == "藥屋少女的呢喃 第三季"
    assert entries[568244]["posterUrl"] == "/api/images/bangumi/cover/l/80/6f/568244_Cj9mZ.jpg"
    assert count(db, "bangumi_season_subject") == 3 and count(db, "bangumi_data_season_item") == 4


async def test_case_7_no_site_answers_and_yesterdays_list_stays(api, sites, db):
    sites.mysql.clear()
    await wall(api)
    sites.mysql.add("bgm_tv")
    sites.down |= BACKUPS
    age(db, KEY, "7 hours")
    assert ids(await wall(api)) == [418229, 568244, 733809]


async def test_case_8_no_site_answers_and_nothing_is_saved(api, sites):
    sites.down |= BACKUPS
    r = await api.get(f"/api/schedule/{KEY}")
    assert r.status_code == 502 and r.json()["code"] == "schedule_unreachable"


async def test_case_9_the_menu_syncs_only_acgsecrets(api, sites, db):
    sites.mysql.clear()
    await wall(api)
    calls = sites.hits("bgm_tv")
    r = await api.post(f"/api/schedule/{KEY}/sync", json={"site": "acgsecrets"})
    assert r.status_code == 200 and r.json() == {"site": "acgsecrets", "shows": 4, "tried": [{"site": "acgsecrets", "ok": True}]}
    assert sites.hits("bgm_tv") == calls and sites.hits("bangumi_data") == 0
    entries = await wall(api)
    assert ids(entries)[:3] == [418229, 568244, 733809] and entries[568244]["nameZh"] == "藥屋少女的呢喃 第三季"


async def test_case_10_the_menu_syncs_bgm_tv_while_it_is_down(api, sites, db):
    sites.down |= {"bangumi_data"}
    await wall(api)
    r = await api.post(f"/api/schedule/{KEY}/sync", json={"site": "bgm_tv"})
    assert r.status_code == 502 and r.json()["code"] == "bangumi_unreachable"
    assert ids(await wall(api)) == [568244, 554779, 412008]


async def test_case_11_with_three_sites_saved_bgm_tv_names_the_show(api, sites):
    for site in ("acgsecrets", "bangumi_data"):
        assert (await api.post(f"/api/schedule/{KEY}/sync", json={"site": site})).status_code == 200
    sites.mysql.clear()
    assert (await api.post(f"/api/schedule/{KEY}/sync", json={"site": "bgm_tv"})).status_code == 200
    assert (await wall(api))[568244]["nameZh"] == "藥屋少女的呢喃 第三季"


async def test_case_12_a_show_only_acgsecrets_has_can_be_tracked(api, sites, db, monkeypatch, tmp_path):
    async def search(q):
        return []

    async def details(tmdb_id):
        return tmdb.TmdbShow(tmdb_id=tmdb_id, name_zh="學生會也有洞！", name_original="生徒会にも穴はある！", name_en=None,
                             first_air_year=2026, first_air_date="2026-10-03", overview="", poster_url=None, animation=True,
                             tvdb_id=None)

    monkeypatch.setattr(tmdb, "search", search)
    monkeypatch.setattr(tmdb, "details", details)
    monkeypatch.setattr(get_settings(), "library_dir", tmp_path / "media")
    sites.down |= {"bangumi_data"}
    assert (await wall(api))[554779]["status"]["tracked"] is False
    match = await api.post("/api/schedule/entries/554779/match")
    assert match.status_code == 200 and match.json()["entry"]["nameZh"] == "學生會也有洞！"
    r = await api.post("/api/anime/add", json={"tmdbId": 990001, "bangumiId": 554779})
    assert r.status_code == 200, r.text
    # no TheTVDB id yet: one season stands in, so the tile is added and the season can be tracked
    assert db.execute("SELECT season_number, episode_count, bangumi_subject_id FROM anime_tvdb_season").fetchall() == [(1, 0, 554779)]
    assert (await wall(api))[554779]["status"]["added"] is True
    r = await api.post("/api/anime", json={"tmdbId": 990001, "seasonNumber": 1, "mode": "manual"})
    assert r.status_code == 200, r.text
    assert (await wall(api))[554779]["status"]["tracked"] is True


async def test_sync_by_the_list_always_downloads_and_says_what_it_tried(api, sites):
    await api.post(f"/api/schedule/{KEY}/sync", json={"site": "bangumi_data"})
    r = await api.post(f"/api/schedule/{KEY}/sync", json={"site": None})
    assert r.status_code == 200
    assert r.json() == {"site": "bangumi_data", "shows": 4, "tried": [{"site": "bgm_tv", "ok": False}, {"site": "bangumi_data", "ok": True}]}
    assert sites.hits("bangumi_data") == 2
    sites.down |= BACKUPS
    r = await api.post(f"/api/schedule/{KEY}/sync", json={})
    assert r.status_code == 502 and r.json()["code"] == "schedule_unreachable"


async def test_sync_refuses_a_site_or_season_it_does_not_know(api, sites):
    assert (await api.post(f"/api/schedule/{KEY}/sync", json={"site": "mikan"})).status_code == 422
    assert (await api.post("/api/schedule/2026-05/sync", json={"site": None})).status_code == 404
    assert sites.calls == []


async def kusuriya(session) -> tuple[int, int]:
    """藥師少女的獨語 season 3, episode 1 on 2026-10-02 (season 95 on the server), not linked to a Bangumi id."""
    from app.services import catalog
    from tests.factories import weekly

    anime = await catalog.ensure_anime(session, tmdb_id=219246, tvdb_id=None, name_zh="藥師少女的獨語", name_original="薬屋のひとりごと",
                                       name_en="The Apothecary Diaries", year=2023, folder="/media/The Apothecary Diaries (2023)")
    season = await catalog.ensure_season(session, anime, 3, weekly(date(2026, 10, 2), 12, season=3), mode="manual")
    await session.commit()
    return anime.id, season.id


async def test_the_anime_page_line_names_the_site_its_name_came_from(api, sites, session):
    anime_id, _ = await kusuriya(session)
    line = lambda r: r.json()["seasons"][0]["schedule"]  # noqa: E731
    assert line(await api.get(f"/api/anime/{anime_id}")) is None
    await api.post(f"/api/schedule/{KEY}/sync", json={"site": "bangumi_data"})
    assert line(await api.get(f"/api/anime/{anime_id}")) == {
        "nameZh": "藥師少女的獨語 第三季", "weekday": 5, "premiere": "2026-10-02", "site": "bangumi_data"}
    sites.mysql.clear()
    await api.post(f"/api/schedule/{KEY}/sync", json={"site": "bgm_tv"})
    assert line(await api.get(f"/api/anime/{anime_id}")) == {
        "nameZh": "藥屋少女的呢喃 第三季", "weekday": 5, "premiere": "2026-10-02", "site": "bgm_tv"}


async def test_anime_sync_syncs_the_season_its_first_episode_aired_in(api, sites, session, db):
    _, season_id = await kusuriya(session)
    r = await api.post(f"/api/seasons/{season_id}/schedule-sync", json={"site": None})
    assert r.status_code == 200, r.text
    assert r.json() == {"site": "bangumi_data", "shows": 4, "tried": [{"site": "bgm_tv", "ok": False}, {"site": "bangumi_data", "ok": True}],
                        "schedule": {"nameZh": "藥師少女的獨語 第三季", "weekday": 5, "premiere": "2026-10-02", "site": "bangumi_data"}}
    assert db.execute("SELECT year, month FROM bangumi_data_season").fetchall() == [(2026, 10)]
    r = await api.post(f"/api/seasons/{season_id}/schedule-sync", json={"site": "acgsecrets"})
    assert r.json()["site"] == "acgsecrets" and r.json()["schedule"]["site"] == "bangumi_data"
    sites.down.add("syoboi")
    r = await api.post(f"/api/seasons/{season_id}/schedule-sync", json={"site": "syoboi"})
    assert r.status_code == 502 and r.json()["code"] == "syoboi_unreachable"
    db.execute("UPDATE anime_episode SET air_date = NULL")
    assert (await api.post(f"/api/seasons/{season_id}/schedule-sync", json={"site": None})).status_code == 404
    assert (await api.post("/api/seasons/999999/schedule-sync", json={"site": None})).status_code == 404


async def test_probe_counts_what_a_site_lists_and_saves_nothing(api, sites, db):
    sites.mysql.clear()
    counts = {}
    for site in ("bgm_tv", "bangumi_data", "acgsecrets", "syoboi"):
        r = await api.post("/api/settings/test-schedule-source", json={"site": site})
        assert r.status_code == 200, r.text
        assert r.json()["site"] == site and r.json()["latencyMs"] >= 0
        counts[site] = r.json()["count"]
    assert counts == {"bgm_tv": 3, "bangumi_data": 6, "acgsecrets": 44, "syoboi": 3}
    for table in ("bangumi_season", "bangumi_subject", "bangumi_data_season", "bangumi_data_item", "acgsecrets_season",
                  "acgsecrets_anime", "syoboi_quarter", "syoboi_title"):
        assert count(db, table) == 0, table


async def test_probe_of_a_site_that_answers_html_is_its_unreachable_code(api, sites):
    sites.down |= BACKUPS
    for site, code in (("bgm_tv", "bangumi_unreachable"), ("bangumi_data", "bangumi_data_unreachable"),
                       ("acgsecrets", "acgsecrets_unreachable"), ("syoboi", "syoboi_unreachable")):
        r = await api.post("/api/settings/test-schedule-source", json={"site": site})
        assert r.status_code == 502 and r.json()["code"] == code, site
    assert (await api.post("/api/settings/test-schedule-source", json={"site": "mikan"})).status_code == 422


TEMPAL = bangumi.WallEntry(bangumi_id=657656, name_zh="裝備我最強", name_ja="テムパル～アイテムの力～", weekday=5, premiere="2026-10-02",
                           cover_path=None, score=5.5)
SHOWS = {
    283692: tmdb.TmdbShow(tmdb_id=283692, name_zh="一覺醒來就有了最強裝備跟太空船 決定以自家獨棟建築為目標當傭兵自由過活",
                          name_original="目覚めたら最強装備と宇宙船持ちだったので、一戸建て目指して傭兵として自由に生きたい",
                          name_en="Reborn as a Space Mercenary", first_air_year=2026, first_air_date="2026-10-04", overview="",
                          poster_url=None, animation=True, tvdb_id=459942),
    324502: tmdb.TmdbShow(tmdb_id=324502, name_zh="裝備仔", name_original="テムパル～アイテムの力～", name_en="Overgeared",
                          first_air_year=2026, first_air_date="2026-10-02", overview="", poster_url=None, animation=True, tvdb_id=478752),
}
SEARCHES = {"裝備我最強": [283692], "テムパル～アイテムの力～": [324502], "テムパル": [324502]}  # what TMDB answered on 2026-12-06
FIRST_EPISODE = {459942: date(2026, 10, 4), 478752: date(2026, 10, 2)}


@pytest.fixture
def tempal(monkeypatch, fake):
    """裝備我最強 on the Schedule: TMDB finds the wrong show by its Chinese name and Overgeared by its Japanese name."""
    fake.entries = [TEMPAL]

    async def search(q):
        return [SHOWS[i] for i in SEARCHES.get(q, [])]

    async def details(tmdb_id):
        return SHOWS[tmdb_id]

    async def series(tvdb_id):
        return tvdb.TvdbSeries(tvdb_id=tvdb_id, name="", name_en=None, name_zhtw=None, year=2026, status="continuing",
                               episodes=weekly(FIRST_EPISODE[tvdb_id], 12))

    monkeypatch.setattr(tmdb, "search", search)
    monkeypatch.setattr(tmdb, "details", details)
    monkeypatch.setattr(tvdb, "series", series)


async def tile(api) -> dict:
    r = await api.get(f"/api/schedule/{NOW_KEY}")
    assert r.status_code == 200, r.text
    return next(e for e in r.json()["entries"] if e["bangumiId"] == 657656)


async def test_match_finds_the_show_by_the_japanese_name_too_and_your_own_search_ranks_against_the_tile(api, tempal):
    await tile(api)
    r = await api.post("/api/schedule/entries/657656/match")
    assert r.status_code == 200, r.text
    assert [(c["tmdbId"], c["confidence"], c["why"], c["suggestedSeason"], c["inLibrary"]) for c in r.json()["candidates"]] == [
        (324502, "high", {"sameName": True, "premiereDays": 0}, 1, None),
        (283692, "medium", {"sameName": False, "premiereDays": 2}, 1, None)]
    r = await api.post("/api/schedule/entries/657656/match", json={"q": "テムパル"})
    assert [(c["tmdbId"], c["confidence"]) for c in r.json()["candidates"]] == [(324502, "high")]


async def test_wall_says_added_for_a_tile_added_as_a_show_with_no_tracked_season(api, tempal):
    assert (await tile(api))["status"] == {"tracked": False}
    r = await api.post("/api/anime/add", json={"tmdbId": 324502, "bangumiId": 657656, "seasonNumber": 1})
    assert r.status_code == 200, r.text
    anime_id = r.json()["animeId"]
    assert (await tile(api))["status"] == {
        "tracked": False, "added": True, "animeId": anime_id, "seasonNumber": 1, "seasonsInLibrary": []}
    assert (await api.post("/api/anime", json={"tmdbId": 324502, "seasonNumber": 1, "mode": "manual"})).status_code == 200
    status = (await tile(api))["status"]
    assert (status["tracked"], status["animeId"], status["seasonNumber"]) == (True, anime_id, 1)


async def test_the_anime_page_line_comes_from_the_tile_the_season_was_added_as(api, tempal):
    await tile(api)
    r = await api.post("/api/anime/add", json={"tmdbId": 283692, "bangumiId": 657656, "seasonNumber": 1})
    anime_id = r.json()["animeId"]
    assert (await api.post("/api/anime", json={"tmdbId": 283692, "seasonNumber": 1, "mode": "manual"})).status_code == 200
    line = (await api.get(f"/api/anime/{anime_id}")).json()["seasons"][0]["schedule"]
    assert (line["nameZh"], line["premiere"]) == ("裝備我最強", "2026-10-02")


# --- a tile is your show by TMDB's id first, then by its title ---------------------------------------------------------

REZERO = "Re：從零開始的異世界生活"


def wall_entry(bangumi_id: int, name_zh: str, name_ja: str, premiere: str) -> bangumi.WallEntry:
    return bangumi.WallEntry(bangumi_id=bangumi_id, name_zh=name_zh, name_ja=name_ja, weekday=3, premiere=premiere, cover_path=None, score=None)


async def have(session, tmdb_id, name_zh, name_ja, seasons, owned=()):
    """A show with {season: (first air date, episodes)}, all tracked; `owned` are (season, episode) with a file."""
    from sqlalchemy import select

    from app.models import AnimeEpisode, AnimeTvdbSeason
    from app.services import catalog

    anime = await catalog.ensure_anime(session, tmdb_id=tmdb_id, tvdb_id=None, name_zh=name_zh, name_original=name_ja, name_en=None,
                                       year=2016, folder=f"/media/{name_zh}")
    for n, (first, count_) in seasons.items():
        session.add(AnimeTvdbSeason(anime_id=anime.id, season_number=n, episode_count=count_, first_air_date=first))
        season = await catalog.ensure_season(session, anime, n, weekly(first, count_, season=n), mode="manual")
        for ep in (await session.scalars(select(AnimeEpisode).where(AnimeEpisode.anime_season_id == season.id))).all():
            if (n, ep.episode_number) in owned:
                ep.anime_episode_state_code, ep.file_path = "in_library", f"/media/{name_zh}/S{n:02d}E{ep.episode_number:02d}.mkv"
    await session.commit()
    return anime


def tmdb_row(db, bangumi_id, tmdb_id):
    db.execute("INSERT INTO bangumi_data_item (bangumi_subject_id, name_ja, begin_time, tmdb_id) VALUES (%s, '', now(), %s)", (bangumi_id, tmdb_id))


async def statuses(api, key) -> dict[int, dict]:
    r = await api.get(f"/api/schedule/{key}")
    assert r.status_code == 200, r.text
    return {e["bangumiId"]: e["status"] for e in r.json()["entries"]}


async def test_a_tile_is_your_show_by_its_tmdb_id_whatever_its_title_and_both_halves_are_one_season(api, fake, session, db):
    anime = await have(session, 65942, "Re:從零開始的異世界生活", "Re:ゼロから始める異世界生活",
                       {1: (date(2016, 4, 4), 25), 4: (date(2026, 4, 8), 19)}, owned={(4, 1), (4, 2)})
    fake.entries = [wall_entry(547888, f"{REZERO} 第四季 喪失篇", "Re:ゼロから始める異世界生活 4th season 喪失編", "2026-04-08"),
                    wall_entry(633836, "完全不同的名字", "奪還編", "2026-08-12")]
    tmdb_row(db, 547888, 65942)
    tmdb_row(db, 633836, 65942)
    s = await statuses(api, "2026-04")
    assert {k: s[547888][k] for k in ("tracked", "animeId", "seasonNumber", "owned", "total")} == {
        "tracked": True, "animeId": anime.id, "seasonNumber": 4, "owned": 2, "total": 19}
    assert (s[633836]["animeId"], s[633836]["seasonNumber"]) == (anime.id, 4)  # no season in its name: the date says it


async def test_a_later_japanese_run_keeps_the_titles_season(api, fake, session, db):
    await have(session, 98123, "仙王的日常生活", "仙王的日常生活", {1: (date(2020, 1, 18), 15), 2: (date(2021, 10, 30), 12)}, owned={(1, 1)})
    fake.entries = [wall_entry(247977, "仙王的日常生活", "不死身な僕の日常", "2025-10-01"),
                    wall_entry(320218, "仙王的日常生活 第二季", "不死身な僕の日常 シーズン2", "2026-01-14")]
    tmdb_row(db, 247977, 98123)
    tmdb_row(db, 320218, 98123)
    s = await statuses(api, "2025-10")
    assert (s[247977]["seasonNumber"], s[247977]["owned"], s[320218]["seasonNumber"]) == (1, 1, 2)


async def test_a_tile_with_no_tmdb_id_is_found_by_title_with_the_season_in_the_middle(api, fake, session):
    anime = await have(session, 65942, "Re:從零開始的異世界生活", "Re:ゼロから始める異世界生活", {4: (date(2026, 4, 8), 19)}, owned={(4, 1)})
    fake.entries = [wall_entry(547888, f"{REZERO} 第四季 喪失篇", "Re:ゼロから始める異世界生活 4th season 喪失編", "2026-04-08"),
                    wall_entry(1, "從零開始的另一部", "ゼロから", "2026-04-08")]
    s = await statuses(api, "2026-04")
    assert (s[547888]["animeId"], s[547888]["owned"]) == (anime.id, 1) and s[1] == {"tracked": False}


async def test_a_tile_lists_the_other_seasons_you_have(api, fake, session, db):
    anime = await have(session, 134667, "轉生就是劍", "転生したら剣でした", {1: (date(2022, 9, 28), 12), 2: (date(2026, 10, 7), 12)},
                       owned={(1, n) for n in range(1, 13)})
    fake.entries = [wall_entry(412008, "轉生就是劍 第二季", "転生したら剣でしたⅡ", "2026-10-07"), wall_entry(2, "轉生就是劍 第三季", "", "2027-04-07")]
    tmdb_row(db, 412008, 134667)
    s = await statuses(api, "2026-10")
    assert (s[412008]["tracked"], s[412008]["owned"], s[412008]["seasonsInLibrary"]) == (True, 0, [1])
    # a season nobody tracks: the tile still opens your show
    assert s[2] == {"tracked": False, "animeId": anime.id, "seasonNumber": 3, "seasonsInLibrary": [1]}


@pytest.mark.parametrize(("zh", "ja", "day", "season"), [
    ("青之驅魔師 京都不淨王篇", "青の祓魔師 京都不浄王篇", "2017-01-07", 2),  # no number: by its premiere
    ("青之驅魔師 第四季", "", "2017-01-07", 2),  # TheTVDB has no season 4, and lists this premiere as season 2
    ("青之驅魔師 第四季", "", "2026-01-07", 4),  # nor one near this date: a season it doesn't list yet
    ("青之驅魔師 第二季", "", "2024-01-07", 2),
    ("青之驅魔師", "青の祓魔師", None, 1),
])
def test_which_season_a_tile_is(zh, ja, day, season):
    from app.services import schedule

    spans = {1: (date(2011, 4, 17), date(2011, 10, 2)), 2: (date(2017, 1, 7), date(2017, 3, 25)), 3: (date(2024, 1, 7), None)}
    assert schedule.season_for(zh, ja, date.fromisoformat(day) if day else None, spans) == season
