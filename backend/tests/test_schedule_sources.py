"""The Schedule's four sites: a sync stops at the first site that answers and writes only that site's tables; the page
takes each field of a show from the highest site that has it. All through the local server playing the four sites."""
from app.services import schedule

KEY = "2026-10"


def count(db, table: str) -> int:
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def by_id(shows):
    return {s.bangumi_id: s for s in shows}


async def test_the_list_stops_at_the_first_site_that_answers(sites, session, db):
    r = await schedule.sync_season(session, KEY, None, force=True)
    assert (r.site, r.shows) == ("bangumi_data", 4)
    assert r.tried == [{"site": "bgm_tv", "ok": False}, {"site": "bangumi_data", "ok": True}]
    assert sites.hits("acgsecrets") == sites.hits("syoboi") == 0
    assert count(db, "bangumi_data_season_item") == 4 and count(db, "bangumi_subject") == count(db, "acgsecrets_anime") == 0


async def test_a_fresh_backup_counts_as_an_answer_without_a_download(sites, session):
    await schedule.sync_season(session, KEY, "bangumi_data")
    r = await schedule.sync_season(session, KEY, None, force=False)
    assert (r.site, r.shows, r.tried) == ("bangumi_data", 4, [{"site": "bgm_tv", "ok": False}, {"site": "bangumi_data", "ok": True}])
    assert sites.hits("bangumi_data") == 1
    forced = await schedule.sync_season(session, KEY, None, force=True)
    assert forced.site == "bangumi_data" and sites.hits("bangumi_data") == 2


async def test_one_site_writes_only_its_own_tables(sites, session, db):
    sites.mysql.clear()
    r = await schedule.sync_season(session, KEY, "acgsecrets")
    assert (r.site, r.shows, r.tried) == ("acgsecrets", 4, [{"site": "acgsecrets", "ok": True}])
    assert sites.hits("bgm_tv") == sites.hits("bangumi_data") == sites.hits("syoboi") == 0
    assert count(db, "bangumi_subject") == count(db, "bangumi_data_item") == count(db, "syoboi_title") == 0
    await schedule.sync_season(session, KEY, "bgm_tv")
    assert count(db, "bangumi_subject") == 3
    assert db.execute("SELECT name_zh FROM acgsecrets_anime WHERE id = 2279").fetchone()[0] == "藥師少女的獨語 第三季 前半"


async def test_a_site_that_does_not_answer_is_its_own_error_and_writes_nothing(sites, session, db):
    sites.down.add("acgsecrets")
    try:
        await schedule.sync_season(session, KEY, "acgsecrets")
        raise AssertionError("no error")
    except schedule.BangumiError as e:
        assert e.code == "acgsecrets_unreachable"
    assert count(db, "acgsecrets_season") == 0


async def test_each_field_comes_from_the_highest_site_that_has_it(sites, session):
    await schedule.sync_season(session, KEY, "acgsecrets")
    s = by_id(await schedule.wall(session, KEY))[568244]
    assert (s.name_zh, s.site, s.premiere, s.weekday) == ("藥師少女的獨語 第三季 前半", "acgsecrets", "2026-10-02", 5)
    assert s.poster_url.startswith("/api/images/acgsecrets/img/af/")
    await schedule.sync_season(session, KEY, "bangumi_data")
    s = by_id(await schedule.wall(session, KEY))[568244]
    assert (s.name_zh, s.site) == ("藥師少女的獨語 第三季", "bangumi_data")
    assert s.poster_url.startswith("/api/images/acgsecrets/")  # bangumi-data has no cover
    sites.mysql.clear()
    await schedule.sync_season(session, KEY, "bgm_tv")
    shows = await schedule.wall(session, KEY)
    s = by_id(shows)[568244]
    assert (s.name_zh, s.site, s.score) == ("藥屋少女的呢喃 第三季", "bgm_tv", 7.9)
    assert s.poster_url == "/api/images/bangumi/cover/l/80/6f/568244_Cj9mZ.jpg"
    # bgm.tv's order first, then bangumi-data's other shows, then acgsecrets'; Dreamland has no Bangumi id and is left off
    assert [x.bangumi_id for x in shows] == [418229, 568244, 733809, 636023, 412008, 661692, 554779]
    sites.mysql.add("bgm_tv")
    await schedule.sync_season(session, KEY, None, force=True)  # bangumi-data answers today: bgm.tv's name stays
    assert by_id(await schedule.wall(session, KEY))[568244].name_zh == "藥屋少女的呢喃 第三季"


async def test_a_blank_bgm_tv_cover_falls_to_acgsecrets(sites, session, db):
    sites.mysql.clear()
    await schedule.sync_season(session, KEY, "bgm_tv")
    await schedule.sync_season(session, KEY, "acgsecrets")
    db.execute("UPDATE bangumi_subject SET cover_path = NULL WHERE id = 568244")
    shows = by_id(await schedule.wall(session, KEY))
    assert shows[568244].poster_url.startswith("/api/images/acgsecrets/img/af/")
    assert shows[568244].name_zh == "藥屋少女的呢喃 第三季"
    assert shows[733809].poster_url is None  # no site has a cover for it


async def test_syoboi_titles_take_chinese_names_from_the_other_sites(sites, session, db):
    db.execute("INSERT INTO bangumi_subject (id, name_zh, name_ja, air_weekday, premiere_date) VALUES "
               "(568244, '藥屋少女的呢喃 第三季', '薬屋のひとりごと 第3期', 5, '2026-10-02'), "
               "(622288, 'FX戰士久留美', 'FX戦士くるみちゃん', 3, '2026-10-01')")
    r = await schedule.sync_season(session, KEY, "syoboi")
    assert (r.site, r.shows) == ("syoboi", 3)
    shows = await schedule.wall(session, KEY)
    assert [(s.bangumi_id, s.name_zh, s.site) for s in shows] == [
        (568244, "藥屋少女的呢喃 第三季", "bgm_tv"), (622288, "FX戰士久留美", "bgm_tv")]
    assert count(db, "syoboi_title") == 3  # ぷちきゅあ シーズン4 is saved with no Bangumi id, and left off the page


async def test_a_season_no_site_has_is_none(sites, session):
    assert await schedule.wall(session, KEY) is None
