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
