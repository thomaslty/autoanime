from datetime import date

import pytest

from app.services import bangumi, tmdb, tvdb

pytestmark = pytest.mark.network


async def test_tmdb_gives_the_taiwan_name_and_the_tvdb_id():
    show = await tmdb.details(123249)
    assert (show.name_zh, show.name_en, show.tvdb_id, show.first_air_year) == ("戀上換裝娃娃", "My Dress-Up Darling", 401233, 2022)


async def test_tmdb_search_in_chinese():
    results = await tmdb.search("葬送的芙莉蓮")
    assert results[0].tmdb_id == 209867


async def test_a_tvdb_id_finds_its_tmdb_show():
    assert await tmdb.find_by_tvdb(421583) == 204635  # Orb
    assert await tmdb.find_by_tvdb(441738) is None    # Slime: Visions of Coleus: TMDB has no show with this id


async def test_tvdb_seasons_match_sonarr():
    darling = await tvdb.series(401233)
    assert darling.name_en == "My Dress-Up Darling" and darling.status == "ended"
    assert (len(darling.season(1)), len(darling.season(2))) == (12, 12)
    assert darling.season(1)[0].title == "Someone Who Lives in the Exact Opposite World as Me"
    frieren = await tvdb.series(424536)
    assert (len(frieren.season(1)), len(frieren.season(2))) == (28, 10)


async def test_bangumi_this_season_in_taiwan_names():
    entries = await bangumi.calendar()
    assert len(entries) > 50
    assert all(e.weekday in range(1, 8) for e in entries)


def test_season_index_around_today():
    idx = bangumi.season_index(date(2026, 11, 30))
    assert [s["key"] for s in idx] == ["2027-01", "2026-10", "2026-07", "2026-04", "2026-01"]
    assert idx[1]["current"] and idx[0]["upcoming"]
