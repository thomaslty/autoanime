"""bangumi-data, the Schedule's second site: its season list and its own tables, on real items from 0.3.239."""
import json
from datetime import datetime, timezone

import pytest

from app.services import bangumi_data
from tests.schedule_sites_server import DATA

ITEMS = json.loads((DATA / "bangumi-data.json").read_text())


def test_a_season_keeps_the_tv_and_web_shows_that_begin_in_it_in_japan_time():
    items = bangumi_data.parse(ITEMS, 2026, 10)
    assert [i.bangumi_subject_id for i in items] == [568244, 636023, 412008, 661692]  # not the movie 502499, not July's 558064
    fool = items[-1]
    assert (fool.name_ja, fool.name_zh) == ("フールナイト", "愚者之夜")
    assert fool.begin_time == datetime(2026, 11, 25, 16, 0, tzinfo=timezone.utc)
    assert bangumi_data.japan_date(fool.begin_time).isoformat() == "2026-11-26"


def test_only_simplified_becomes_taiwan_traditional():
    tank = next(i for i in bangumi_data.parse(ITEMS, 2026, 10) if i.bangumi_subject_id == 636023)
    assert tank.name_zh == "戰車椅子"


async def test_sync_saves_only_into_the_bangumi_data_tables(sites, session, db):
    assert await bangumi_data.sync(session, "2026-10") == 4
    rows = db.execute(
        "SELECT i.bangumi_subject_id, l.position FROM bangumi_data_season_item l "
        "JOIN bangumi_data_item i ON i.id = l.bangumi_data_item_id JOIN bangumi_data_season s ON s.id = l.bangumi_data_season_id "
        "WHERE s.year = 2026 AND s.month = 10 ORDER BY l.position").fetchall()
    assert rows == [(568244, 1), (636023, 2), (412008, 3), (661692, 4)]
    assert db.execute("SELECT count(*) FROM bangumi_subject").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM acgsecrets_anime").fetchone()[0] == 0


async def test_a_season_bangumi_data_has_nothing_for_is_an_error(sites, session):
    with pytest.raises(bangumi_data.BangumiDataError):
        await bangumi_data.sync(session, "2027-01")


async def test_a_page_that_is_not_json_is_bangumi_data_unreachable(sites, session):
    sites.mysql.add("bangumi_data")
    with pytest.raises(bangumi_data.BangumiDataError) as e:
        await bangumi_data.sync(session, "2026-10")
    assert e.value.code == "bangumi_data_unreachable"


def saved(db) -> dict[int, int | None]:
    return dict(db.execute("SELECT bangumi_subject_id, tmdb_id FROM bangumi_data_item").fetchall())


@pytest.mark.parametrize(("site_id", "tmdb_id"), [
    ("tv/134667/season/2", 134667), ("tv/220542/season/1/episode/49", 220542), ("tv/326247", 326247),
    ("movie/532321", None), ("tv/94664/season/0/episode/3", None), ("tv/94664/season/0", None), (None, None),
])
def test_a_show_keeps_its_tmdb_id_and_a_film_or_a_special_has_none(site_id, tmdb_id):
    item = {"sites": [{"site": "bangumi", "id": "1"}, *([{"site": "tmdb", "id": site_id}] if site_id else [])]}
    assert bangumi_data.tmdb_id_of(item) == tmdb_id


async def test_every_show_is_saved_with_its_tmdb_id_and_no_tile_is_added_to_a_season(sites, session, db):
    assert await bangumi_data.save_all(session) == 5  # the TV and web shows of any season, not the film 502499
    assert saved(db) == {412008: 134667, 568244: 220542, 661692: 326247, 636023: 320377, 558064: 286346}
    assert db.execute("SELECT count(*) FROM bangumi_data_season_item").fetchone()[0] == 0
    await bangumi_data.save_all(session)
    assert len(saved(db)) == 5


async def test_a_season_sync_keeps_the_tmdb_id_too(sites, session, db):
    await bangumi_data.sync(session, "2026-10")
    assert saved(db)[412008] == 134667


async def test_the_list_is_fetched_once_a_day_and_again_soon_after_a_failure(sites, db):
    from app import queue

    sites.down.add("bangumi_data")
    assert await queue.refresh_bangumi_data() == 0 and saved(db) == {}
    sites.down.clear()
    assert await queue.refresh_bangumi_data() == 5
    assert await queue.refresh_bangumi_data() == 0 and sites.hits("bangumi_data") == 2
    db.execute("UPDATE bangumi_data_item SET updated_time = now() - interval '25 hours'")
    assert await queue.refresh_bangumi_data() == 5


async def test_a_season_sync_does_not_stand_in_for_the_daily_fetch(sites, session, db):
    from app import queue

    await bangumi_data.sync(session, "2026-10")
    assert await queue.refresh_bangumi_data() == 5


async def test_an_old_show_never_lends_its_bangumi_id_to_a_new_one_with_the_same_name(sites, session):
    """The daily list holds every show since 1960; acgsecrets and syoboi are still joined by name to the seasons you opened."""
    from app.services import schedule
    from app.services.names import normalize

    await bangumi_data.save_all(session)
    assert await schedule.known_names(session) == {}
    await bangumi_data.sync(session, "2026-10")
    assert (await schedule.known_names(session))[normalize("フールナイト")] == 661692
