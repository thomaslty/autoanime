"""cal.syoboi.jp, the Schedule's fourth site: Japanese names only, on the real 2026q4 page cut to 3 titles."""
import pytest

from app.services import syoboi
from app.services.names import normalize
from tests.schedule_sites_server import DATA

HTML = (DATA / "syoboi-2026q4.html").read_text()


def test_each_title_keeps_its_tid_and_first_air_date():
    assert [(t.id, t.name_ja, t.premiere_date.isoformat()) for t in syoboi.parse(HTML)] == [
        (8073, "ぷちきゅあ シーズン4", "2026-10-01"), (8025, "薬屋のひとりごと(第3期)", "2026-10-02"),
        (7998, "FX戦士くるみちゃん", "2026-10-01")]


def test_the_season_key_picks_the_quarter_page():
    assert syoboi.quarter_of("2026-10") == (2026, 4)
    assert syoboi.quarter_of("2027-01") == (2027, 1)


async def test_a_tid_acgsecrets_links_takes_its_bangumi_id_and_a_title_no_site_knows_has_none(sites, session, db):
    db.execute("INSERT INTO acgsecrets_anime (id, bangumi_subject_id, syoboi_title_id, name_zh, name_ja) "
               "VALUES (2279, 568244, 8025, '藥師少女的獨語 第三季 前半', '薬屋のひとりごと 第3期 第1クール')")
    assert await syoboi.sync(session, "2026-10", {normalize("FX戦士くるみちゃん"): 622288}) == 3
    assert dict(db.execute("SELECT id, bangumi_subject_id FROM syoboi_title").fetchall()) == {8073: None, 8025: 568244, 7998: 622288}
    assert db.execute("SELECT year, quarter FROM syoboi_quarter").fetchall() == [(2026, 4)]
    assert sites.hits("syoboi") == 1


async def test_a_quarter_page_that_is_down_is_syoboi_unreachable(sites, session):
    sites.down.add("syoboi")
    with pytest.raises(syoboi.SyoboiError) as e:
        await syoboi.sync(session, "2026-10", {})
    assert e.value.code == "syoboi_unreachable"
