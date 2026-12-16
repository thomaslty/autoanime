"""Unmatched folders: what is in /media that no show has, whose show code, the AI or you name, and Match."""
import errno
from datetime import date

import httpx
import pytest
from sqlalchemy import func, select, text

from app import queue
from app.config import get_settings
from app.db import SessionLocal
from app.main import create_app
from app.models import Anime, AnimeEpisode, AnimeSeason
from app.services import folders, library, llm, tmdb, tvdb
from tests import llm_server
from tests.factories import taikong, weekly
from tests.llm_server import LlmServer

ORB = "Orb - On the Movements of the Earth (2024) [tvdb-421583]"
RAW = "[DBD-Raws][超超超超超喜欢你的100个女孩子][01-12TV全集][1080P]"


def show(tmdb_id, tvdb_id, zh, ja, en, first, alt=()):
    return tmdb.TmdbShow(tmdb_id=tmdb_id, name_zh=zh, name_original=ja, name_en=en, first_air_year=int(first[:4]), first_air_date=first,
                         overview="", poster_url=None, animation=True, tvdb_id=tvdb_id, alt_titles=list(alt))


# What TMDB and TheTVDB answered on 2026-12-16.
SHOWS = {s.tmdb_id: s for s in (
    show(204635, 421583, "地。-關於地球的運動-", "チ。―地球の運動について―", "Orb: On the Movements of the Earth", "2024-10-05"),
    show(223564, 424435, "超超超超超喜歡你的100個女朋友", "君のことが大大大大大好きな100人の彼女",
         "The 100 Girlfriends Who Really, Really, Really, Really, Really Love You", "2023-10-08"),
    show(72304, 325862, "Fate/Apocrypha", "Fate/Apocrypha", "Fate/Apocrypha", "2017-07-02", alt=["命运／外典"]),
    show(209867, 424536, "葬送的芙莉蓮", "葬送のフリーレン", "Frieren: Beyond Journey's End", "2023-09-29"))}
SEARCHES = {"君のことが大大大大大好きな100人の彼女": [223564], "命运 外典": [72304], "Frieren": [209867], "葬送的芙莉蓮": [209867]}
EPISODES = {421583: weekly(date(2024, 10, 5), 25), 424435: weekly(date(2023, 10, 8), 12) + weekly(date(2025, 1, 12), 12, season=2),
            325862: weekly(date(2017, 7, 2), 25), 424536: weekly(date(2023, 9, 29), 28) + weekly(date(2026, 1, 16), 10, season=2)}


@pytest.fixture
def sites(monkeypatch):
    async def find_by_tvdb(tvdb_id):
        return next((s.tmdb_id for s in SHOWS.values() if s.tvdb_id == tvdb_id), None)

    async def search(q):
        return [SHOWS[i] for i in SEARCHES.get(q, [])]

    async def details(tmdb_id):
        return SHOWS[tmdb_id]

    async def series(tvdb_id):
        s = next(s for s in SHOWS.values() if s.tvdb_id == tvdb_id)
        return tvdb.TvdbSeries(tvdb_id=tvdb_id, name=s.name_original, name_en=s.name_en, name_zhtw=None, year=s.first_air_year,
                               status="ended", episodes=EPISODES[tvdb_id])

    for module, name, fn in ((tmdb, "find_by_tvdb", find_by_tvdb), (tmdb, "search", search), (tmdb, "details", details), (tvdb, "series", series)):
        monkeypatch.setattr(module, name, fn)


@pytest.fixture
async def api(sites):
    async with queue.proc_app.open_async():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
            yield client


@pytest.fixture
def ai(monkeypatch):
    s = LlmServer()
    llm_server.use(monkeypatch, s)
    monkeypatch.setattr(llm, "_folders", {})
    yield s
    s.close()


def put(*parts):
    path = get_settings().library_dir.joinpath(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def orb(count=3):
    return [put(ORB, "Season 01", f"Orb - S01E{n:02d} - x.mkv") for n in range(1, count + 1)]


def raw(count=3):
    return [put(RAW, f"[DBD-Raws][超超超超超喜欢你的100个女孩子][{n:02d}][1080P][BDRip].mkv") for n in range(1, count + 1)]


async def listed(api):
    r = await api.get("/api/folders")
    assert r.status_code == 200, r.text
    return {f["folder"]: f for f in r.json()}


async def match(api, folder, tmdb_id, season=None):
    r = await api.post("/api/folders/match", json={"folder": folder, "tmdbId": tmdb_id, "seasonNumber": season})
    assert r.status_code == 200, r.text
    return r.json()


async def episodes(api, anime_id, season=1):
    detail = (await api.get(f"/api/anime/{anime_id}")).json()
    s = next(s for s in detail["seasons"] if s["number"] == season)
    return detail, s, {e["number"]: e for e in s["episodes"]}


async def test_a_folder_no_show_has_is_listed_with_its_seasons(api, session):
    anime, _ = await taikong(session)
    await session.commit()
    put("Reborn as a Space Mercenary (2026) [tvdb-459942]", "Season 01", "x - S01E01.mkv")  # a show you have
    (get_settings().library_dir / "Empty").mkdir()
    put("Only subtitles", "a.ass")
    orb()
    put(ORB, "Specials", "Orb - S00E01.mkv")
    raw()
    put(RAW, "[DBD-Raws][超超超超超喜欢你的100个女孩子][NCOP][1080P].mkv")
    assert await listed(api) == {
        ORB: {"folder": ORB, "files": 4, "seasons": [{"number": 0, "files": 1}, {"number": 1, "files": 3}], "noSeason": 0, "unread": 0},
        RAW: {"folder": RAW, "files": 4, "seasons": [], "noSeason": 3, "unread": 1}}
    assert (await api.get("/api/system/status")).json()["unmatchedFolders"] == 2


async def test_a_folder_with_an_id_is_found_by_code(api):
    orb()
    r = (await api.get("/api/folders/code", params={"folder": ORB})).json()
    assert (r["by"], r["sure"], [c["tmdbId"] for c in r["candidates"]]) == ("id", True, [204635])
    assert r["candidates"][0]["seasons"] == [{"number": 1, "episodeCount": 25, "airDate": "2024-10-05"}]


@pytest.mark.parametrize(("folder", "by", "sure", "found"), [
    ("[DBD-Raws][命运 外典][01-25TV全集][1080P]", "title", True, [72304]),   # exactly one of its other names
    ("葬送的芙莉蓮 (2023)", "title", True, [209867]),
    ("葬送的芙莉蓮 (1999)", "title", False, [209867]),                       # another year: you decide
    ("[VCB-Studio] Frieren [Ma10p_1080p]", "title", False, [209867]),      # found, but not its whole name
    (RAW, None, False, []),
])
async def test_a_folder_with_no_id_is_searched_by_its_title(api, folder, by, sure, found):
    put(folder, "01.mkv")
    r = (await api.get("/api/folders/code", params={"folder": folder})).json()
    assert (r["by"], r["sure"], [c["tmdbId"] for c in r["candidates"]]) == (by, sure, found)


@pytest.mark.parametrize(("name", "title"), [
    ("[DBD-Raws][命运 外典][01-12TV全集][1080P][BDRip][HEVC-10bit][FLAC][MKV]", "命运 外典"),
    ("[VCB-Studio] Sousou no Frieren [Ma10p_1080p]", "Sousou no Frieren"),
    ("Sousou.no.Frieren.S01.1080p.BluRay.x265-GROUP", "Sousou no Frieren"),
    ("【喵萌奶茶屋】葬送的芙莉莲 第一季 全集", "葬送的芙莉莲"),
    ("Orb - On the Movements of the Earth (2024) [tvdb-421583]", "Orb - On the Movements of the Earth"),
    ("[Frieren]", "Frieren"),
])
def test_the_title_in_a_folders_name(name, title):
    assert folders.title_of(name) == title


async def test_the_ai_names_the_folder_and_tmdb_gives_the_show(api, ai):
    ai.reply = {"name_ja": "君のことが大大大大大好きな100人の彼女", "name_en": "", "confidence": 0.98, "reason": "簡體中文名"}
    raw()
    r = (await api.post("/api/folders/ai", json={"folder": RAW})).json()
    assert (r["state"], r["confidence"], r["reason"], [c["tmdbId"] for c in r["candidates"]]) == ("answered", 0.98, "簡體中文名", [223564])


async def test_a_show_with_another_id_than_the_folders_is_never_offered(api, ai, monkeypatch):
    """TMDB deleted Visions of Coleus: its title finds only the main show, whose Season 1 its 3 episodes would become."""
    folder = "Frieren - Visions (2023) [tvdb-441738]"
    put(folder, "Season 01", "Frieren - Visions - S01E01 - x.mkv")
    monkeypatch.setitem(SEARCHES, "Frieren - Visions", [209867])
    r = (await api.get("/api/folders/code", params={"folder": folder})).json()
    assert (r["by"], r["sure"], r["candidates"]) == (None, False, [])
    ai.reply = {"name_ja": "葬送のフリーレン 幻影", "name_en": "Frieren", "confidence": 0.95, "reason": "x"}
    r = (await api.post("/api/folders/ai", json={"folder": folder})).json()
    assert (r["state"], r["name"], r["candidates"]) == ("silent", "葬送のフリーレン 幻影", [])


async def test_the_ai_off_silent_or_naming_a_show_tmdb_does_not_have(api, ai, session):
    raw()
    ask = lambda: api.post("/api/folders/ai", json={"folder": RAW})  # noqa: E731
    ai.reply = "I cannot tell."
    assert (await ask()).json() == {"state": "silent", "name": None, "confidence": None, "reason": None, "candidates": []}
    ai.reply = {"name_ja": "存在しない", "name_en": "", "confidence": 0.9, "reason": "x"}
    r = (await ask()).json()
    assert (r["state"], r["name"], r["candidates"]) == ("silent", "存在しない", [])
    await session.execute(text("UPDATE app_setting SET llm_enabled = false"))
    await session.commit()
    calls = len(ai.calls)
    assert (await ask()).json()["state"] == "off" and len(ai.calls) == calls


async def test_matching_puts_every_episode_in_the_library_and_downloads_nothing(api):
    files = orb()
    before = [(p, p.stat().st_mtime_ns, p.read_bytes()) for p in files]
    r = await match(api, ORB, 204635)
    assert {k: r[k] for k in ("linked", "alreadyHad", "unread")} == {"linked": 3, "alreadyHad": 0, "unread": 0}
    detail, season, eps = await episodes(api, r["animeId"])
    assert detail["folder"].endswith("/" + ORB) and season["mode"] == "manual"
    assert [eps[n]["state"] for n in (1, 2, 3, 4)] == ["in_library"] * 3 + ["wanted"] and eps[1]["file"]["path"] == str(files[0])
    assert await listed(api) == {} and (await api.get("/api/system/status")).json()["unmatchedFolders"] == 0
    async with SessionLocal() as s:
        assert await s.scalar(text("SELECT count(*) FROM procrastinate_jobs WHERE task_name = 'download_episode'")) == 0
    assert [(p, p.stat().st_mtime_ns, p.read_bytes()) for p in files] == before


async def test_your_own_pick_wins_over_the_id_in_the_name(api):
    orb()
    r = await match(api, ORB, 209867)  # the folder says Orb; you say Frieren
    detail, _, eps = await episodes(api, r["animeId"])
    assert (detail["nameZh"], eps[1]["state"]) == ("葬送的芙莉蓮", "in_library") and await listed(api) == {}
    later = await api.post("/api/anime", json={"tmdbId": 204635, "seasonNumber": 1, "mode": "manual"})  # tracking Orb never takes them back
    _, _, eps = await episodes(api, later.json()["animeId"])
    assert eps[1]["state"] == "wanted"


async def test_files_with_no_season_go_to_the_season_you_pick_and_later_ones_follow(api):
    raw(2)
    r = await match(api, RAW, 223564, season=2)
    assert r["linked"] == 2
    _, season, eps = await episodes(api, r["animeId"], season=2)
    assert season["mode"] == "manual" and [eps[n]["state"] for n in (1, 2, 3)] == ["in_library", "in_library", "wanted"]
    raw(3)
    assert await queue.reconcile_library() == 0
    _, _, eps = await episodes(api, r["animeId"], season=2)
    assert eps[3]["state"] == "in_library"


async def test_a_later_download_of_a_release_folder_gets_a_folder_named_the_sonarr_way(api):
    """Your files stay in the release folder and are followed there; a new one never takes its name from [DBD-Raws][…]."""
    raw(2)
    r = await match(api, RAW, 223564, season=1)
    raw(3)
    await queue.reconcile_library()
    detail, _, eps = await episodes(api, r["animeId"])
    assert detail["folder"].endswith("/The 100 Girlfriends Who Really, Really, Really, Really, Really Love You (2023) [tvdb-424435]")
    assert [eps[n]["state"] for n in (1, 2, 3, 4)] == ["in_library"] * 3 + ["wanted"] and RAW in eps[3]["file"]["path"]
    assert await listed(api) == {}


async def test_a_show_tmdb_has_no_thetvdb_id_for_takes_the_folders(api, monkeypatch):
    folder = "Frieren Special (2023) [tvdb-424536]"
    put(folder, "Season 01", "Frieren Special - S01E01.mkv")
    monkeypatch.setitem(SHOWS, 1, show(1, None, "芙莉蓮特別篇", "フリーレン特別編", "Frieren Special", "2023-09-29"))
    monkeypatch.delitem(SHOWS, 209867)
    EPISODES_OF = tvdb.series

    async def series(tvdb_id):
        return tvdb.TvdbSeries(tvdb_id=tvdb_id, name="x", name_en="Frieren Special", name_zhtw=None, year=2023, status="ended",
                               episodes=EPISODES[tvdb_id]) if tvdb_id == 424536 else await EPISODES_OF(tvdb_id)
    monkeypatch.setattr(tvdb, "series", series)
    monkeypatch.setitem(SEARCHES, "Frieren Special", [1])
    r = (await api.get("/api/folders/code", params={"folder": folder})).json()
    assert r["sure"] and [s["number"] for s in r["candidates"][0]["seasons"]] == [1, 2]
    assert (await match(api, folder, 1))["linked"] == 1 and await listed(api) == {}


async def test_a_folder_none_of_whose_files_can_be_matched_stays_on_the_list(api, monkeypatch):
    put("No list", "Season 01", "x - S01E01.mkv")
    monkeypatch.setitem(SHOWS, 1, show(1, None, "無集數", "集数なし", "No list", "2023-09-29"))
    r = await api.post("/api/folders/match", json={"folder": "No list", "tmdbId": 1})
    assert (r.status_code, r.json()["code"]) == (409, "folder_not_matched")
    assert "No list" in await listed(api)
    async with SessionLocal() as s:
        assert await s.scalar(select(func.count()).select_from(Anime)) == 0


async def test_files_of_a_season_the_show_does_not_have_go_to_the_season_you_pick(api):
    put("Orb second half (2025)", "Season 02", "Orb - S02E14.mkv")
    r = await match(api, "Orb second half (2025)", 204635, season=1)
    _, _, eps = await episodes(api, r["animeId"])
    assert r["linked"] == 1 and eps[14]["state"] == "in_library"


async def test_matching_to_a_show_you_have_keeps_its_own_folder(api):
    orb(2)
    first = await match(api, ORB, 204635)
    extra = "地 BD"
    put(extra, "Season 01", "Orb - S01E02.mkv")  # a second copy
    kept = put(extra, "Season 01", "Orb - S01E03.mkv")
    put(extra, "Season 01", "Orb - menu.mkv")
    r = await match(api, extra, 204635)
    assert r == {"animeId": first["animeId"], "linked": 1, "alreadyHad": 1, "unread": 1}
    detail, _, eps = await episodes(api, r["animeId"])
    assert detail["folder"].endswith("/" + ORB) and eps[3]["file"]["path"] == str(kept) and ORB in eps[2]["file"]["path"]


@pytest.mark.parametrize("folder", ["../", "..", "/etc", "Nope", f"{ORB}/Season 01", ""])
async def test_a_path_outside_the_list_is_404(api, folder):
    orb()
    for r in (await api.get("/api/folders/code", params={"folder": folder}), await api.post("/api/folders/ai", json={"folder": folder}),
              await api.post("/api/folders/match", json={"folder": folder, "tmdbId": 204635})):
        assert r.status_code == 404 and r.json()["code"] == "not_found"
    async with SessionLocal() as s:
        assert await s.scalar(select(func.count()).select_from(Anime)) == 0


async def test_media_away_is_503_and_saves_nothing(api, monkeypatch):
    orb()

    def lost(path):
        raise OSError(errno.EHOSTDOWN, "Host is down", str(path))

    monkeypatch.setattr(library, "show_files", lost)
    for r in (await api.get("/api/folders"), await api.get("/api/folders/code", params={"folder": ORB}),
              await api.post("/api/folders/match", json={"folder": ORB, "tmdbId": 204635})):
        assert r.status_code == 503 and r.json()["code"] == "library_unreachable"
    async with SessionLocal() as s:
        assert await s.scalar(select(func.count()).select_from(AnimeSeason)) == 0
        assert await s.scalar(select(func.count()).select_from(AnimeEpisode)) == 0
