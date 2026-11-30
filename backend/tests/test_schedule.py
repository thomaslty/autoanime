"""The Schedule page's season list lives in the database: fetched once, again after 6 h while the season runs, and still
shown when Bangumi is down."""
from datetime import date

import httpx
import pytest

from app import queue
from app.main import create_app
from app.services import bangumi, tmdb

NOW_KEY = bangumi.season_key(date.today())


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
def fake(monkeypatch):
    f = FakeBangumi([entry(418229, "魔法少女育成計劃 restart", "cover/l/52/fe/418229_gcFij.jpg"), entry(390200, "列女戰紀：女媧石記")])
    monkeypatch.setattr(bangumi, "season_entries", f.season_entries)
    return f


@pytest.fixture
async def api():
    async with queue.proc_app.open_async():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
            yield client


def age(db, key: str, interval: str):
    year, month = key.split("-")
    db.execute(f"UPDATE bangumi_season SET updated_time = now() - interval '{interval}' WHERE year = {int(year)} AND month = {int(month)}")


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
    assert r.status_code == 502 and r.json()["code"] == "bangumi_unreachable"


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
