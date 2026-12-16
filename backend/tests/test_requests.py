"""Requests: a user asks for a show from a Schedule tile or a Search result; the admin sees everyone's, adds the show
(the request turns Added) or declines it. Through the real routes, signed in through the fake Authentik."""
from datetime import date

import pytest

from app.services import tmdb, tvdb
from tests.factories import TAIKONG, weekly
from tests.oidc_server import ADMIN, GUEST, USER
from tests.test_auth import api, oidc, sign_in  # noqa: F401 (fixtures)
from tests.test_schedule import NOW_KEY, fake  # noqa: F401 (fixture)

DUNGEON = tmdb.TmdbShow(tmdb_id=207784, name_zh="迷宮飯", name_original="ダンジョン飯", name_en="Delicious in Dungeon",
                        first_air_year=2024, first_air_date="2024-01-04", overview="", animation=True, tvdb_id=None,
                        poster_url="https://image.tmdb.org/t/p/w342/6kp5sZvgm0tc3fZ2h4FR0wMm2pK.jpg")
SPACE = tmdb.TmdbShow(tmdb_id=283692, name_zh=TAIKONG, name_original="目覚めたら最強装備と宇宙船持ちだったので", name_en="Reborn as a Space Mercenary",
                      first_air_year=2026, first_air_date="2026-10-04", overview="", poster_url=None, animation=True, tvdb_id=459942)


@pytest.fixture
def shows(monkeypatch):
    """TMDB and TheTVDB answer from here; `calls` counts the TMDB detail reads."""
    calls = []

    async def details(tmdb_id):
        calls.append(tmdb_id)
        if tmdb_id == 404:
            raise tmdb.TmdbError("tmdb_unreachable")
        return {DUNGEON.tmdb_id: DUNGEON, SPACE.tmdb_id: SPACE}[tmdb_id]

    async def search(q):
        return [DUNGEON]

    async def series(tvdb_id):
        return tvdb.TvdbSeries(tvdb_id=tvdb_id, name=SPACE.name_original, name_en=SPACE.name_en, name_zhtw=TAIKONG, year=2026,
                               status="continuing", episodes=weekly(date(2026, 10, 4), 12))

    monkeypatch.setattr(tmdb, "details", details)
    monkeypatch.setattr(tmdb, "search", search)
    monkeypatch.setattr(tvdb, "series", series)
    return calls


async def as_person(api, oidc, person):
    api.cookies.clear()
    await sign_in(api, oidc, person)


async def test_a_user_requests_a_schedule_show_and_the_wall_says_requested(api, oidc, fake):
    await as_person(api, oidc, USER)
    wall = {e["bangumiId"]: e for e in (await api.get(f"/api/schedule/{NOW_KEY}")).json()["entries"]}
    assert wall[418229]["status"]["requested"] is False
    r = await api.post("/api/requests", json={"bangumiId": 418229})
    assert r.status_code == 200, r.text
    body = r.json()
    assert {k: body[k] for k in ("state", "source", "bangumiId", "tmdbId", "nameZh", "posterUrl", "animeId")} == {
        "state": "waiting", "source": "schedule", "bangumiId": 418229, "tmdbId": None, "nameZh": "魔法少女育成計劃 restart",
        "posterUrl": "/api/images/bangumi/cover/l/52/fe/418229_gcFij.jpg", "animeId": None}
    assert body["requestedBy"] == {"name": "Ling Chen"}
    data = (await api.get(f"/api/schedule/{NOW_KEY}")).json()
    wall = {e["bangumiId"]: e for e in data["entries"]}
    assert wall[418229]["status"]["requested"] is True and wall[390200]["status"]["requested"] is False
    assert data["lateNight"] == "same_night"


async def test_a_user_requests_a_tmdb_show_and_the_name_comes_from_tmdb(api, oidc, shows):
    await as_person(api, oidc, USER)
    assert [s["requested"] for s in (await api.get("/api/tmdb/search", params={"q": "迷宮飯"})).json()] == [False]
    r = (await api.post("/api/requests", json={"tmdbId": 207784})).json()
    assert {k: r[k] for k in ("source", "tmdbId", "nameZh", "nameOriginal", "firstAirYear", "posterUrl")} == {
        "source": "search", "tmdbId": 207784, "nameZh": "迷宮飯", "nameOriginal": "ダンジョン飯", "firstAirYear": 2024,
        "posterUrl": "/api/images/tmdb/w342/6kp5sZvgm0tc3fZ2h4FR0wMm2pK.jpg"}
    assert [s["requested"] for s in (await api.get("/api/tmdb/search", params={"q": "迷宮飯"})).json()] == [True]


async def test_an_unknown_show_or_tmdb_down_says_why(api, oidc, shows):
    await as_person(api, oidc, USER)
    assert (await api.post("/api/requests", json={"bangumiId": 999999})).json()["code"] == "not_found"
    r = await api.post("/api/requests", json={"tmdbId": 404})
    assert (r.status_code, r.json()["code"]) == (502, "tmdb_unreachable")
    assert (await api.post("/api/requests", json={})).status_code == 422


async def test_asking_twice_returns_the_same_request(api, oidc, shows):
    await as_person(api, oidc, USER)
    first = (await api.post("/api/requests", json={"tmdbId": 207784})).json()
    again = (await api.post("/api/requests", json={"tmdbId": 207784})).json()
    assert first["id"] == again["id"] and shows == [207784]
    assert len((await api.get("/api/requests")).json()) == 1


async def test_a_declined_show_can_be_requested_again(api, oidc, shows):
    await as_person(api, oidc, USER)
    first = (await api.post("/api/requests", json={"tmdbId": 207784})).json()
    await as_person(api, oidc, ADMIN)
    declined = (await api.post(f"/api/requests/{first['id']}/decline")).json()
    assert declined["state"] == "declined"
    await as_person(api, oidc, USER)
    again = (await api.post("/api/requests", json={"tmdbId": 207784})).json()
    assert again["id"] != first["id"] and again["state"] == "waiting"


async def test_a_user_sees_only_their_own_requests_and_the_admin_sees_all(api, oidc, shows, fake):
    await as_person(api, oidc, USER)
    await api.post("/api/requests", json={"tmdbId": 207784})
    await as_person(api, oidc, {**GUEST, "groups": ["autoanime-users"]})
    await api.get(f"/api/schedule/{NOW_KEY}")
    await api.post("/api/requests", json={"bangumiId": 418229})
    assert [r["nameZh"] for r in (await api.get("/api/requests")).json()] == ["魔法少女育成計劃 restart"]
    await as_person(api, oidc, ADMIN)
    listing = (await api.get("/api/requests")).json()
    assert [(r["nameZh"], r["requestedBy"]["name"]) for r in listing] == [("魔法少女育成計劃 restart", "Aiko Sato"), ("迷宮飯", "Ling Chen")]


async def test_adding_the_show_turns_every_waiting_request_added(api, oidc, shows, fake):
    await as_person(api, oidc, USER)
    await api.get(f"/api/schedule/{NOW_KEY}")
    tile = (await api.post("/api/requests", json={"bangumiId": 418229})).json()
    other = (await api.post("/api/requests", json={"bangumiId": 390200})).json()
    await as_person(api, oidc, ADMIN)
    assert (await api.get("/api/system/status")).json()["waitingRequests"] == 2
    added = (await api.post("/api/anime/add", json={"tmdbId": 283692, "bangumiId": 418229})).json()
    states = {r["id"]: (r["state"], r["animeId"]) for r in (await api.get("/api/requests")).json()}
    assert states == {tile["id"]: ("added", added["animeId"]), other["id"]: ("waiting", None)}
    assert (await api.get("/api/system/status")).json()["waitingRequests"] == 1


async def test_adding_a_searched_show_answers_its_request(api, oidc, shows):
    await as_person(api, oidc, USER)
    asked = (await api.post("/api/requests", json={"tmdbId": 283692})).json()
    await as_person(api, oidc, ADMIN)
    added = (await api.post("/api/anime/add", json={"tmdbId": 283692})).json()
    assert [(r["id"], r["state"], r["animeId"]) for r in (await api.get("/api/requests")).json()] == [(asked["id"], "added", added["animeId"])]


async def test_a_user_gets_403_on_decline(api, oidc, shows):
    await as_person(api, oidc, USER)
    asked = (await api.post("/api/requests", json={"tmdbId": 207784})).json()
    r = await api.post(f"/api/requests/{asked['id']}/decline")
    assert (r.status_code, r.json()["code"]) == (403, "forbidden")


async def test_status_counts_the_waiting_requests(api, oidc, shows):
    await as_person(api, oidc, ADMIN)
    assert (await api.get("/api/system/status")).json()["waitingRequests"] == 0
    await as_person(api, oidc, USER)
    await api.post("/api/requests", json={"tmdbId": 207784})
    await as_person(api, oidc, ADMIN)
    assert (await api.get("/api/system/status")).json()["waitingRequests"] == 1
