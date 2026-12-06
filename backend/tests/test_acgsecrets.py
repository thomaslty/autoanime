"""acgsecrets.hk, the Schedule's third site: the season page read show by show, on the real 202610 page cut to 4 shows."""
import pytest

from app.services import acgsecrets
from app.services.names import normalize
from tests.schedule_sites_server import DATA

HTML = (DATA / "acgsecrets-202610.html").read_text()


def test_each_show_keeps_its_bangumi_tv_id_and_syoboi_tid():
    shows = acgsecrets.parse(HTML, 2026, 10)
    first = shows[0]
    assert (first.id, first.bangumi_subject_id, first.syoboi_title_id) == (2279, 568244, 8025)
    assert (first.name_zh, first.name_ja) == ("藥師少女的獨語 第三季 前半", "薬屋のひとりごと 第3期 第1クール")
    assert first.cover_path.startswith("img/af/af4edb783166c7ce696d987c718a56f9/")
    dream = next(s for s in shows if s.id == 2339)
    assert (dream.bangumi_subject_id, dream.syoboi_title_id, dream.name_ja) == (None, 8031, "dreamland")


def test_the_date_comes_from_the_broadcast_text_not_the_first_stream():
    shows = {s.bangumi_subject_id: s for s in acgsecrets.parse(HTML, 2026, 10)}
    assert shows[412008].premiere_date.isoformat() == "2026-10-07"  # its onairtime is 2026-10-01, the first stream
    assert shows[554779].premiere_date.isoformat() == "2026-10-03"  # 每週六深夜／24時30分


def test_a_december_start_on_a_january_page_is_the_year_before():
    assert acgsecrets.broadcast_date("12月28日起／每週日／23時0分", 2027, 1).isoformat() == "2026-12-28"
    assert acgsecrets.broadcast_date("播放日期未定", 2027, 1) is None


async def test_a_show_without_a_link_takes_the_id_of_a_saved_show_with_the_same_japanese_name(sites, session, db):
    assert await acgsecrets.sync(session, "2026-10", {normalize("Dreamland"): 559080}) == 4
    ids = dict(db.execute("SELECT id, bangumi_subject_id FROM acgsecrets_anime").fetchall())
    assert ids[2339] == 559080 and ids[2279] == 568244
    assert db.execute("SELECT count(*) FROM acgsecrets_season_anime").fetchone()[0] == 4
    assert db.execute("SELECT count(*) FROM bangumi_subject").fetchone()[0] == 0


async def test_a_show_without_a_link_or_a_saved_match_keeps_no_bangumi_id(sites, session, db):
    await acgsecrets.sync(session, "2026-10", {})
    assert db.execute("SELECT bangumi_subject_id FROM acgsecrets_anime WHERE id = 2339").fetchone()[0] is None


async def test_a_season_page_that_is_missing_is_acgsecrets_unreachable(sites, session):
    with pytest.raises(acgsecrets.AcgsecretsError) as e:
        await acgsecrets.sync(session, "2026-07", {})
    assert e.value.code == "acgsecrets_unreachable"
