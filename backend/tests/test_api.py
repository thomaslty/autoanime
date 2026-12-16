"""The HTTP API on the local database: the screens' JSON, errors as {code, detail}, and live events."""
import asyncio
import hashlib
import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select, text, update

from app import queue
from app.config import get_settings
from app.db import SessionLocal
from app.main import create_app
from app.models import Anime, AnimeEpisode, AnimeSeason, AnimeSeasonRelease, StorageOutage, Torrent
from app.services import catalog, dmhy, finder, storage, tmdb, tvdb
from tests.factories import TAIKONG, weekly
from tests.feed_server import FeedServer, rss
from tests.jellyfin_server import ANIME, KEY as JF_KEY, JellyfinServer
from tests.test_subgroups import ADWEB_FILTER, NIA_FILTER, link_14_titles

FEEDS = Path(__file__).parent / "data" / "feeds"
ORIGINAL = "目覚めたら最強装備と宇宙船持ちだったので、一戸建て目指して傭兵として自由に生きたい"
ANI_FILTER = f"[ANi]  {TAIKONG} - :ep: [1080P]:*:"
MAGNET = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=%5BManual%5D%20Ep%2003.mkv"


@pytest.fixture
def media(tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "library_dir", tmp_path / "media")
    monkeypatch.setattr(s, "downloads_dir", tmp_path / "downloads")
    (tmp_path / "media").mkdir()
    (tmp_path / "downloads").mkdir()
    return tmp_path / "media"


@pytest.fixture
async def api(media, monkeypatch):
    async def details(tmdb_id):
        return tmdb.TmdbShow(tmdb_id=tmdb_id, name_zh=TAIKONG, name_original=ORIGINAL, name_en="Reborn as a Space Mercenary",
                             first_air_year=2026, first_air_date="2026-10-04", overview="", poster_url=None, animation=True,
                             tvdb_id=459942)

    async def series(tvdb_id):
        return tvdb.TvdbSeries(tvdb_id=tvdb_id, name=ORIGINAL, name_en="Reborn as a Space Mercenary: I Woke Up Piloting the Strongest Starship!",
                               name_zhtw=TAIKONG, year=2026, status="continuing", episodes=weekly(date(2026, 10, 4), 12))

    monkeypatch.setattr(tmdb, "details", details)
    monkeypatch.setattr(tvdb, "series", series)
    async with queue.proc_app.open_async():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
            yield client


@pytest.fixture
def feeds():
    server = FeedServer()
    server.feeds["/ani.xml"] = (FEEDS / "ani_taikongchuan.xml").read_text()
    yield server
    server.close()


async def track(api, feeds, mode="manual"):
    r = await api.post("/api/anime", json={
        "tmdbId": 283692, "seasonNumber": 1, "mode": mode,
        "link": {"url": feeds.url("/ani.xml"), "keyword": "ANi 太空船", "group": "ANi", "teamId": None, "filter": ANI_FILTER}})
    assert r.status_code == 200, r.text
    return r.json()


async def test_track_then_list_then_detail(api, feeds):
    tracked = await track(api, feeds)
    listing = (await api.get("/api/anime")).json()
    card = listing["items"][0]
    assert listing["total"] == 1 and card["nameZh"] == TAIKONG and card["mode"] == "manual"
    assert card["folder"].endswith("Reborn as a Space Mercenary - I Woke Up Piloting the Strongest Starship! (2026) [tvdb-459942]")
    detail = (await api.get(f"/api/anime/{tracked['animeId']}")).json()
    season = detail["seasons"][0]
    assert season["links"][0]["group"] == "ANi" and season["links"][0]["matchedCount"] == 9
    eps = {e["number"]: e for e in season["episodes"]}
    assert eps[1]["state"] == "available" and eps[1]["release"]["group"] == "ANi"
    assert eps[12]["state"] == "not_aired" and eps[12]["release"] is None
    missing = await api.get("/api/anime/999999")
    assert missing.status_code == 404 and missing.json() == {"code": "not_found", "detail": {}}


def put(media, *numbers):
    """Files you copied in yourself, in a folder with another title but the show's id."""
    for n in numbers:
        path = media / "Space Mercenary [tvdb-459942]" / "Season 01" / f"Mercenary - S01E{n:02d}.mkv"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


async def downloads_waiting():
    async with SessionLocal() as s:
        return await s.scalar(text("SELECT count(*) FROM procrastinate_jobs WHERE task_name = 'download_episode'"))


async def test_track_shows_the_files_you_already_have(api, feeds, media):
    put(media, 1, 2, 3)
    r = await api.post("/api/anime", json={
        "tmdbId": 283692, "seasonNumber": 1, "mode": "auto", "backfill": True,
        "link": {"url": feeds.url("/ani.xml"), "keyword": "ANi 太空船", "group": "ANi", "teamId": None, "filter": ANI_FILTER}})
    assert r.status_code == 200 and r.json()["queued"] == 6
    detail = (await api.get(f"/api/anime/{r.json()['animeId']}")).json()
    eps = {e["number"]: e for e in detail["seasons"][0]["episodes"]}
    assert [eps[n]["state"] for n in (1, 2, 3, 4)] == ["in_library"] * 3 + ["queued"] and eps[1]["release"] is None
    assert detail["folder"].endswith("/Space Mercenary [tvdb-459942]")


async def test_switching_to_auto_does_not_queue_an_episode_whose_file_is_there(api, feeds, media):
    tracked = await track(api, feeds)  # manual: 9 episodes are Available
    put(media, 1, 2, 3)
    season = (await api.patch(f"/api/seasons/{tracked['seasonId']}", json={"mode": "auto"})).json()
    states = {e["number"]: e["state"] for e in season["episodes"]}
    assert [states[n] for n in (1, 2, 3, 4, 9)] == ["in_library"] * 3 + ["queued"] * 2
    assert await downloads_waiting() == 6


async def test_switching_to_auto_is_refused_while_media_is_away(api, feeds, media, monkeypatch):
    tracked = await track(api, feeds)
    monkeypatch.setattr(get_settings(), "library_dir", media.parent / "unmounted")
    r = await api.patch(f"/api/seasons/{tracked['seasonId']}", json={"mode": "auto"})
    assert r.status_code == 503 and r.json()["code"] == "library_unreachable"
    async with SessionLocal() as s:
        assert (await s.get(AnimeSeason, tracked["seasonId"])).download_mode_code == "manual"
    assert await downloads_waiting() == 0


async def test_a_show_with_no_english_name_anywhere_gets_a_romaji_folder(api, feeds, monkeypatch):
    async def details(tmdb_id):
        return tmdb.TmdbShow(tmdb_id=tmdb_id, name_zh="勇者隊伍的會計師", name_original="勇者パーティーの会計士", name_en=None,
                             first_air_year=2026, first_air_date="2026-10-04", overview="", poster_url=None, animation=True,
                             tvdb_id=480028, alt_titles=["勇者队伍的会计师"])

    async def series(tvdb_id):
        return tvdb.TvdbSeries(tvdb_id=tvdb_id, name="勇者パーティーの会計士", name_en=None, name_zhtw=None, year=2026,
                               status="continuing", episodes=weekly(date(2026, 10, 4), 12), aliases=["勇者隊伍的會計師"])

    async def search(query):
        return [await details(300028)]

    monkeypatch.setattr(tmdb, "details", details)
    monkeypatch.setattr(tvdb, "series", series)
    monkeypatch.setattr(tmdb, "search", search)
    found = (await api.get("/api/tmdb/search", params={"q": "勇者"})).json()
    assert found[0]["tvdbName"] == "Yuusha Party no Kaikeishi"
    tracked = await track(api, feeds)
    card = next(c for c in (await api.get("/api/anime")).json()["items"] if c["id"] == tracked["animeId"])
    assert card["folder"].endswith("/Yuusha Party no Kaikeishi (2026) [tvdb-480028]")


async def test_library_facets_show_ended_and_missing(api, db):
    async with SessionLocal() as session:
        for tmdb_id, status, owned in ((1, "ended", 12), (2, "ended", 10), (3, "continuing", 3)):
            anime = await catalog.ensure_anime(session, tmdb_id=tmdb_id, tvdb_id=tmdb_id, name_zh=f"番{tmdb_id}", name_original=f"アニメ{tmdb_id}",
                                               name_en=f"Show {tmdb_id}", year=2025, status=status)
            season = await catalog.ensure_season(session, anime, 1, weekly(date(2025, 1, 5), 12), mode="manual")
            await session.commit()
            db.execute("UPDATE anime_episode SET anime_episode_state_code = 'in_library', file_path = '/media/x' "
                       "WHERE anime_season_id = %s AND episode_number <= %s", (season.id, owned))
    r = (await api.get("/api/anime", params={"airing": "ended", "files": "missing"})).json()
    assert [c["nameZh"] for c in r["items"]] == ["番2"]
    # Each row counts with the other rows' picks applied: files counts only ended shows, airing counts only missing ones.
    assert r["facets"]["files"] == {"all": 2, "missing": 1, "complete": 1}
    assert r["facets"]["airing"] == {"all": 2, "ended": 1, "between": 1}


async def test_delete_file_marks_removed_and_refuses_without_the_library(api, feeds, media, monkeypatch):
    tracked = await track(api, feeds)
    file = media / "Show (2026) [tvdb-459942]" / "Season 01" / "ep1.mp4"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"x" * 10)
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        ep.anime_episode_state_code, ep.file_path, ep.file_size_bytes = "in_library", str(file), 10
        ep2 = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 2))
        ep2.anime_episode_state_code, ep2.file_path = "in_library", str(media / "ep2.mp4")
        await session.commit()
        ep_id, ep2_id = ep.id, ep2.id
    r = await api.delete(f"/api/episodes/{ep_id}/file")
    assert r.status_code == 200 and r.json()["state"] == "removed" and not file.exists()
    assert r.json()["history"][-1]["kind"] == "file_deleted"
    monkeypatch.setattr(get_settings(), "library_dir", media.parent / "unmounted")
    r = await api.delete(f"/api/episodes/{ep2_id}/file")
    assert r.status_code == 409 and r.json()["code"] == "library_unreachable"
    detail = (await api.get(f"/api/anime/{tracked['animeId']}")).json()
    assert detail["libraryOffline"] is True
    assert {e["number"]: e["state"] for e in detail["seasons"][0]["episodes"]}[2] == "unknown"


async def test_magnet_paste_replaces_the_release(api, feeds):
    await track(api, feeds)
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 3))
        old_release = ep.anime_season_release_id
    r = await api.put(f"/api/episodes/{ep.id}/release", json={"magnet": MAGNET})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["releaseId"] != old_release and out["release"]["source"] == "magnet"
    assert out["release"]["infoHash"] == "0123456789abcdef0123456789abcdef01234567"
    assert out["state"] == "downloading" and out["history"][-1]["kind"] == "release_replaced"
    bad = await api.put(f"/api/episodes/{ep.id}/release", json={"magnet": "not a magnet"})
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_magnet"
    async with SessionLocal() as session:
        other = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 4))
    taken = await api.put(f"/api/episodes/{other.id}/release", json={"releaseId": out["releaseId"]})
    assert taken.status_code == 409 and taken.json() == {"code": "release_in_use", "detail": {"episode": 3}}


async def test_moving_a_subgroup_up_changes_the_finder_recommendation(api, monkeypatch):
    items = dmhy.parse_feed((FEEDS / "taikongchuan.xml").read_text())

    async def search(words):
        return {i.info_hash: finder.Hit(item=i, parsed=finder.titles.parse(i.title), keywords={words[0]}) for i in items}, {w: len(items) for w in words}

    monkeypatch.setattr(finder, "search", search)
    body = {"nameZh": TAIKONG, "nameOriginal": ORIGINAL, "seasonNumber": 1, "episodeCount": 12, "premiere": "2026-10-04", "keywords": ["太空船"]}
    first = (await api.post("/api/seasons/find-releases", json=body)).json()
    assert first["candidates"][0]["group"]["name"] == "ANi"
    groups = (await api.get("/api/subgroups")).json()
    order = [g["id"] for g in groups]
    lolihouse = next(g["id"] for g in groups if g["name"] == "LoliHouse")
    r = await api.put("/api/subgroups/order", json={"ids": [lolihouse] + [i for i in order if i != lolihouse]})
    assert r.status_code == 200, r.text
    second = (await api.post("/api/seasons/find-releases", json=body)).json()
    assert second["candidates"][0]["group"]["name"] == "LoliHouse"


async def test_find_releases_says_jianfan_neifeng_is_inside_the_file(api, monkeypatch):
    items = dmhy.parse_feed((FEEDS / "heise_wuyecao.xml").read_text())   # dmhy's 黑色五葉草 feed, 2026-12-06

    async def search(words):
        return {i.info_hash: finder.Hit(item=i, parsed=finder.titles.parse(i.title), keywords={words[0]}) for i in items}, {w: len(items) for w in words}

    monkeypatch.setattr(finder, "search", search)
    body = {"nameZh": "黑色五葉草", "nameOriginal": "ブラッククローバー", "seasonNumber": 2, "episodeCount": 13, "premiere": "2026-10-03",
            "keywords": ["黑色五葉草"]}
    found = (await api.post("/api/seasons/find-releases", json=body)).json()
    card = next(c for c in found["candidates"] if c["group"]["name"] == "沸班亚马制作组")
    assert (card["subtitleSource"], card["subtitleLanguages"], card["subtitleReadBy"], card["subtitleNote"]) == \
        ("track", ["zh-Hans", "zh-Hant"], "code", None)


BC_FILTER = "黑色五叶草 第二季 - :ep: [BILIBILI WebRip 8K_4320p H265 Veryslow AAC]:*:"


async def test_track_keep_then_pick_one_episode(api):
    server = FeedServer()
    server.feeds["/bc.xml"] = (FEEDS / "heise_wuyecao.xml").read_text()
    try:
        r = await api.post("/api/anime", json={
            "tmdbId": 73223, "seasonNumber": 1, "mode": "manual", "subtitle": "keep",
            "link": {"url": server.url("/bc.xml"), "keyword": "黑色五葉草", "group": "沸班亚马制作组", "teamId": None, "filter": BC_FILTER}})
    finally:
        server.close()
    assert r.status_code == 200, r.text
    season = (await api.get(f"/api/anime/{r.json()['animeId']}")).json()["seasons"][0]
    assert (season["subtitle"], season["subtitleLanguages"]) == ("keep", ["zh-Hans", "zh-Hant"])
    eps = {e["number"]: e for e in season["episodes"]}
    assert eps[8]["subtitle"] is None
    assert eps[8]["subtitlesFound"] == {"from": "title", "hint": "简繁内封字幕", "languages": ["zh-Hans", "zh-Hant"]}
    assert eps[1]["release"] is None and eps[1]["subtitlesFound"] is None
    url = f"/api/episodes/{eps[8]['id']}"
    assert (await api.patch(url, json={"subtitle": "track:zh-Hant"})).json()["subtitle"] == "track:zh-Hant"
    assert (await api.patch(url, json={})).json()["subtitle"] == "track:zh-Hant"     # a missing field changes nothing
    assert (await api.patch(url, json={"subtitle": None})).json()["subtitle"] is None  # back to the season
    bad = await api.patch(url, json={"subtitle": "track:ja"})
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_request"
    patched = (await api.patch(f"/api/seasons/{season['id']}", json={"subtitle": "track:zh-Hans"})).json()
    assert patched["subtitle"] == "track:zh-Hans"
    assert (await api.patch(f"/api/seasons/{season['id']}", json={"subtitle": "nope"})).status_code == 422


async def test_a_show_tracked_with_no_pick_burns_in_the_traditional_track(api, feeds):
    tracked = await track(api, feeds)
    season = (await api.get(f"/api/anime/{tracked['animeId']}")).json()["seasons"][0]
    assert (season["subtitle"], season["subtitleLanguages"]) == ("track:zh-Hant", [])   # ANi's titles say CHT, on the picture


async def test_settings_patch_is_kept(api):
    r = await api.patch("/api/settings", json={"language": "zh-TW", "seeding": {"ratio": 2.5, "days": 3}, "rss": {"intervalMinutes": 30}})
    assert r.status_code == 200
    again = (await api.get("/api/settings")).json()
    assert again["language"] == "zh-TW" and again["titleLanguage"] == "zh-TW"
    assert again["seeding"] == {"ratio": 2.5, "days": 3} and again["rss"]["intervalMinutes"] == 30
    assert "apiKey" not in json.dumps(again["llm"]).replace("apiKeySet", "")


async def test_queues_and_jobs_list(api, feeds):
    tracked = await track(api, feeds)
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
    await queue.defer("download_episode", lock=f"download-{ep.id}", episode_id=ep.id)
    queues = (await api.get("/api/queues")).json()
    download = next(q for q in queues if q["id"] == "download")
    assert download["todo"] == 1
    jobs = (await api.get("/api/jobs", params={"queue": "download"})).json()
    assert len(jobs) == 1 and jobs[0]["status"] == "todo" and jobs[0]["target"]["episode"] == 1
    cancelled = await api.post(f"/api/jobs/{jobs[0]['id']}/cancel")
    assert cancelled.status_code == 200
    assert (await api.get("/api/jobs", params={"queue": "download", "status": "todo"})).json() == []


async def test_retry_runs_a_job_that_waits_for_its_next_try_now(api, feeds):
    await track(api, feeds)
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
    job_id = await queue.defer("download_episode", lock=f"download-{ep.id}", episode_id=ep.id)
    async with SessionLocal() as session:
        await session.execute(text("UPDATE procrastinate_jobs SET attempts = 2, scheduled_at = now() + interval '20 minutes' WHERE id = :id"),
                              {"id": job_id})
        await session.commit()
    waiting = (await api.get("/api/jobs", params={"queue": "download"})).json()[0]
    assert waiting["status"] == "failed" and waiting["nextRetryAt"] is not None
    r = await api.post(f"/api/jobs/{job_id}/retry")
    assert r.status_code == 200
    async with SessionLocal() as session:
        due = await session.scalar(text("SELECT scheduled_at <= now() FROM procrastinate_jobs WHERE id = :id"), {"id": job_id})
    assert due


async def test_match_job_shows_how_many_releases_were_found(api, feeds):
    await track(api, feeds)
    async with SessionLocal() as session:
        season = await session.scalar(select(AnimeSeason))
        releases = await session.scalar(select(func.count()).select_from(AnimeSeasonRelease)
                                        .where(AnimeSeasonRelease.anime_season_id == season.id))
    await queue.defer("match_season", lock=f"match-{season.id}-test", season_id=season.id)
    jobs = (await api.get("/api/jobs", params={"queue": "match"})).json()
    assert releases > 0
    assert jobs[0]["target"]["season"] == 1 and jobs[0]["target"]["found"] == releases


async def test_events_stream_sends_episode_updated(api, feeds):
    await track(api, feeds)
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 5))
    app = create_app()
    sent: asyncio.Queue = asyncio.Queue()
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
             "path": "/api/events", "raw_path": b"/api/events", "root_path": "", "query_string": b"", "headers": [],
             "server": ("test", 80), "client": ("127.0.0.1", 1)}

    async def receive():
        await asyncio.sleep(3600)

    stream = asyncio.create_task(app(scope, receive, sent.put))
    try:
        start = await asyncio.wait_for(sent.get(), 5)
        assert start["status"] == 200 and (b"content-type", b"text/event-stream; charset=utf-8") in start["headers"]
        assert b"connected" in (await asyncio.wait_for(sent.get(), 5))["body"]
        r = await api.post(f"/api/episodes/{ep.id}/skip", json={"skip": True})
        assert r.status_code == 200
        body = b""
        while b"episode.updated" not in body:
            body += (await asyncio.wait_for(sent.get(), 5))["body"]
        event = json.loads(body.decode().split("data: ", 1)[1].split("\n\n", 1)[0])
        assert event["type"] == "episode.updated" and event["payload"]["episode"]["state"] == "skipped"
    finally:
        stream.cancel()


async def test_system_status(api):
    r = (await api.get("/api/system/status")).json()
    assert r["database"] == "ok" and r["library"]["state"] == "ok" and r["downloads"]["state"] == "ok"
    assert [s["id"] for s in r["migration"]["steps"]] == ["autoanime", "sonarr"]


async def test_a_paused_migration_step_keeps_the_import_running(api, db):
    db.execute("INSERT INTO data_migration_step (data_migration_source_code, data_migration_state_code, shows_total, shows_done) "
               "VALUES ('autoanime', 'done', 3, 3)")
    db.execute("INSERT INTO data_migration_step (data_migration_source_code, data_migration_state_code, error_reason_code, next_retry_time) "
               "VALUES ('sonarr', 'failed', 'sonarr_unreachable', now() + interval '60 seconds')")
    m = (await api.get("/api/system/status")).json()["migration"]
    assert m["state"] == "running" and m["finishedAt"] is None
    assert m["steps"][1]["state"] == "failed" and m["steps"][1]["error"]["code"] == "sonarr_unreachable" and m["steps"][1]["nextRetryAt"]


async def test_pasting_a_new_link_url_shows_its_keyword(api, feeds):
    tracked = await track(api, feeds)
    link = (await api.get(f"/api/anime/{tracked['animeId']}")).json()["seasons"][0]["links"][0]
    pasted = feeds.url("/ani.xml") + "?keyword=ani+%E5%A4%AA%E7%A9%BA%E8%88%B9"
    season = (await api.patch(f"/api/links/{link['id']}", json={"url": pasted, "filter": ANI_FILTER})).json()
    assert season["links"][0]["url"] == pasted and season["links"][0]["keyword"] == "ani 太空船"


async def test_a_magnet_libtorrent_refuses_keeps_the_episode_file(api, feeds, media):
    await track(api, feeds)
    file = media / "Show (2026) [tvdb-459942]" / "Season 01" / "ep1.mp4"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"x" * 10)
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        ep.anime_episode_state_code, ep.file_path, ep.file_size_bytes = "in_library", str(file), 10
        await session.commit()
    pasted = "magnet:?xt=urn:btih:1111111111111111111111111111111111111111。"  # copied from a chat line ending in a full stop
    r = await api.put(f"/api/episodes/{ep.id}/release", json={"magnet": pasted})
    assert r.status_code == 400 and r.json()["code"] == "invalid_magnet"
    assert file.exists()


async def test_add_show_saves_its_seasons_tracks_none_and_links_a_tile_the_schedule_has(api, db, monkeypatch):
    r = await api.post("/api/anime/add", json={"tmdbId": 283692, "bangumiId": 999999, "seasonNumber": 1})
    assert r.status_code == 200, r.text
    anime_id = r.json()["animeId"]
    assert r.json() == {"animeId": anime_id, "seasonNumber": 1}
    # a tile no Schedule site ever saved: no link rather than a broken one
    assert db.execute("SELECT season_number, episode_count, bangumi_subject_id FROM anime_tvdb_season").fetchall() == [(1, 12, None)]
    assert db.execute("SELECT count(*) FROM anime_season").fetchone()[0] == 0
    db.execute("INSERT INTO bangumi_subject (id, name_zh, name_ja) VALUES (999999, '太空船', '宇宙船')")
    r = await api.post("/api/anime/add", json={"tmdbId": 283692, "bangumiId": 999999})
    assert r.json() == {"animeId": anime_id, "seasonNumber": 1}
    assert db.execute("SELECT bangumi_subject_id FROM anime_tvdb_season").fetchone()[0] == 999999
    # the same tile added as another show moves there
    taikong_details, taikong_series = tmdb.details, tvdb.series

    async def details(tmdb_id):
        show = await taikong_details(tmdb_id)
        if tmdb_id == 324502:
            show.name_zh, show.name_original, show.name_en, show.tvdb_id = "裝備仔", "テムパル～アイテムの力～", "Overgeared", 478752
        return show

    async def series(tvdb_id):
        s = await taikong_series(tvdb_id)
        s.name_en = "Overgeared" if tvdb_id == 478752 else s.name_en
        return s

    monkeypatch.setattr(tmdb, "details", details)
    monkeypatch.setattr(tvdb, "series", series)
    r = await api.post("/api/anime/add", json={"tmdbId": 324502, "bangumiId": 999999, "seasonNumber": 1})
    assert db.execute("SELECT anime_id FROM anime_tvdb_season WHERE bangumi_subject_id = 999999").fetchone()[0] == r.json()["animeId"]


async def test_anime_page_lists_untracked_seasons_and_my_anime_counts_them(api, monkeypatch):
    async def series(tvdb_id):
        return tvdb.TvdbSeries(tvdb_id=tvdb_id, name=ORIGINAL, name_en="Reborn as a Space Mercenary: I Woke Up Piloting the Strongest Starship!",
                               name_zhtw=TAIKONG, year=2026, status="continuing",
                               episodes=weekly(date(2024, 1, 4), 12, season=1) + weekly(season2, 13, season=2))

    season2 = date.today() - timedelta(days=21)
    monkeypatch.setattr(tvdb, "series", series)
    r = await api.post("/api/anime/add", json={"tmdbId": 283692})
    assert r.status_code == 200, r.text
    anime_id = r.json()["animeId"]
    assert r.json()["seasonNumber"] == 2  # nothing tracked: the last season
    card = (await api.get("/api/anime")).json()["items"][0]
    assert (card["trackedCount"], card["seasonCount"], card["mode"], card["latestSeason"]) == (0, 2, None, None)
    assert card["airing"] == "airing"  # nothing tracked: TheTVDB's last season, 3 weeks into its 13 weeks
    page = (await api.get(f"/api/anime/{anime_id}")).json()
    assert page["airing"] == "airing"
    assert page["tvdbName"] == "Reborn as a Space Mercenary - I Woke Up Piloting the Strongest Starship!"
    assert page["seasons"] == [
        {"id": None, "animeId": anime_id, "number": 1, "tracked": False, "episodeCount": 12, "premiere": "2024-01-04"},
        {"id": None, "animeId": anime_id, "number": 2, "tracked": False, "episodeCount": 13, "premiere": season2.isoformat()}]
    assert (await api.post("/api/anime", json={"tmdbId": 283692, "seasonNumber": 1, "mode": "manual"})).status_code == 200
    seasons = (await api.get(f"/api/anime/{anime_id}")).json()["seasons"]
    assert [(s["number"], s["tracked"], s["episodeCount"]) for s in seasons] == [(1, True, 12), (2, False, 13)]
    assert seasons[0]["id"] and seasons[0]["summary"]["total"] == 12
    card = (await api.get("/api/anime")).json()["items"][0]
    assert (card["trackedCount"], card["seasonCount"], card["mode"], card["latestSeason"]) == (1, 2, "manual", 1)
    assert (await api.post("/api/anime/add", json={"tmdbId": 283692})).json()["seasonNumber"] == 1  # the top tracked season


@pytest.fixture
def jf(monkeypatch):
    server = JellyfinServer()
    monkeypatch.setattr(get_settings(), "jellyfin_url", server.url)
    monkeypatch.setattr(get_settings(), "jellyfin_api_key", JF_KEY)
    yield server
    server.close()


async def test_settings_show_jellyfin_without_the_key(api, jf):
    body = (await api.get("/api/settings")).json()
    assert body["jellyfin"] == {"url": jf.url, "apiKeySet": True, "libraryId": None, "reloadGapSeconds": 30}
    assert JF_KEY not in json.dumps(body)


async def test_the_library_list_comes_from_jellyfin(api, jf):
    r = await api.get("/api/settings/jellyfin-libraries")
    assert r.status_code == 200 and [x["name"] for x in r.json()] == ["Anime", "Movies"]
    assert r.json()[0] == {"id": ANIME, "name": "Anime", "collectionType": "tvshows", "refreshStatus": "Idle"}


async def test_picking_a_library_saves_its_id_and_nothing_but_an_id(api, jf):
    r = await api.patch("/api/settings", json={"jellyfin": {"libraryId": ANIME}})
    assert r.status_code == 200 and r.json()["jellyfin"]["libraryId"] == ANIME
    await api.patch("/api/settings", json={"jellyfin": {"libraryId": "../System/Restart"}})
    assert (await api.get("/api/settings")).json()["jellyfin"]["libraryId"] == ANIME
    r = await api.patch("/api/settings", json={"jellyfin": {"libraryId": None}})
    assert r.json()["jellyfin"]["libraryId"] is None


async def test_jellyfin_test_gives_the_server_name_and_version(api, jf):
    r = await api.post("/api/settings/test-jellyfin")
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True and isinstance(body["latencyMs"], int)
    assert (body["serverName"], body["version"]) == ("autoanime-test", "10.11.8")


async def test_jellyfin_test_with_a_refused_key_or_no_jellyfin_says_so(api, jf, monkeypatch):
    monkeypatch.setattr(get_settings(), "jellyfin_api_key", "wrong")
    r = await api.post("/api/settings/test-jellyfin")
    assert r.status_code == 502 and r.json() == {"code": "jellyfin_key_rejected", "detail": {"status": 401}}
    monkeypatch.setattr(get_settings(), "jellyfin_url", "")
    for r in (await api.post("/api/settings/test-jellyfin"), await api.get("/api/settings/jellyfin-libraries")):
        assert r.status_code == 400 and r.json()["code"] == "jellyfin_not_configured"



async def test_a_hung_media_share_never_stops_the_app_answering(api, monkeypatch):
    real = storage._check

    def hung(code, expect_files):
        if code == "media":
            time.sleep(1)  # the NAS gives no answer
        return real(code, expect_files)

    monkeypatch.setattr(storage, "_check", hung)
    monkeypatch.setattr(storage, "PROBE_SECONDS", 0.2)
    monkeypatch.setattr(storage, "_asking", {})  # no check left running by an earlier test
    status = asyncio.create_task(api.get("/api/system/status"))
    await asyncio.sleep(0.05)
    started = time.monotonic()
    assert (await api.get("/api/health")).status_code == 200
    assert time.monotonic() - started < 0.5
    assert (await status).json()["library"]["state"] == "unreachable"


async def test_the_status_asked_on_every_torrent_update_reads_each_share_once_in_5_seconds(api, monkeypatch):
    real_check, real_usage, reads = storage._check, storage._usage, []

    def check(code, expect_files):
        reads.append(("check", code))
        return real_check(code, expect_files)

    def usage(code):
        reads.append(("usage", code))
        return real_usage(code)

    monkeypatch.setattr(storage, "_check", check)
    monkeypatch.setattr(storage, "_usage", usage)
    monkeypatch.setattr(storage, "_asking", {})
    for _ in range(50):  # the sidebar asks once per torrent update: 81 torrents send about 81 a second
        assert (await api.get("/api/system/status")).json()["library"]["state"] == "ok"
    assert sorted(reads) == [("check", "media"), ("usage", "downloads"), ("usage", "media")]


async def test_replacing_a_release_while_media_is_lost_changes_nothing(api, feeds, media):
    await track(api, feeds)
    file = media / "Show (2026) [tvdb-1]" / "Season 01" / "Show - S01E03 - Three HDTV-1080p.mp4"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"x")
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 3))
        ep.anime_episode_state_code, ep.file_path = "in_library", str(file)
        session.add(Torrent(anime_season_release_id=ep.anime_season_release_id, torrent_state_code="seeding", save_path=str(media.parent / "downloads")))
        await session.commit()
        release_id = ep.anime_season_release_id
    media.chmod(0)  # /media is away
    try:
        r = await api.put(f"/api/episodes/{ep.id}/release", json={"magnet": MAGNET})
    finally:
        media.chmod(0o755)
    assert r.status_code == 409 and r.json() == {"code": "library_unreachable", "detail": {}}
    async with SessionLocal() as session:
        ep = await session.get(AnimeEpisode, ep.id)
        old = await session.scalar(select(Torrent).where(Torrent.anime_season_release_id == release_id))
    assert (ep.anime_season_release_id, ep.file_path, ep.anime_episode_state_code) == (release_id, str(file), "in_library")
    assert old is not None and old.torrent_state_code == "seeding" and file.exists()


async def test_a_job_waiting_for_a_lost_share_says_so_after_a_restart(api, db):
    job_id = await queue.defer("import_episode", lock="import-ep-1", torrent_id=1, episode_id=1)
    db.execute("UPDATE procrastinate_jobs SET attempts = 3, scheduled_at = now() + interval '1 minute' WHERE id = %s", (job_id,))
    queue.job_errors.clear()  # a restart forgets them
    async with SessionLocal() as session:
        session.add(StorageOutage(storage_code="media", error_message="Host is down (errno 112)"))
        await session.commit()
    job = next(j for j in (await api.get("/api/jobs")).json() if j["id"] == job_id)
    assert (job["status"], job["attempts"], job["maxAttempts"]) == ("failed", 3, 5)  # a wait gives its try back, so 5 still holds
    assert job["error"] == {"code": "storage_unreachable", "detail": {"path": str(get_settings().library_dir)}}



# --- a link's group, from the pop-up: link 14 of anime 243 on the server, its real titles --------------------------

async def nia_link(api, feeds, episode_filter: str = NIA_FILTER, group: str | None = "三明治摆烂组") -> tuple[dict, dict]:
    """A second link from a group not on the list (三明治摆烂组 by default), so it is saved with no group (自訂)."""
    tracked = await track(api, feeds)
    start = datetime(2026, 11, 24, 13, tzinfo=timezone.utc)
    feeds.feeds["/nia.xml"] = rss([(t, f"magnet:?xt=urn:btih:{hashlib.sha1(t.encode()).hexdigest()}", start + timedelta(days=7 * (ep - 7), minutes=i))
                                   for ep in (7, 8, 9) for i, t in enumerate(link_14_titles(ep))])
    r = await api.post(f"/api/seasons/{tracked['seasonId']}/links", json={
        "url": feeds.url("/nia.xml"), "keyword": "利斯頓", "group": group, "teamId": None, "filter": episode_filter})
    assert r.status_code == 200, r.text
    return tracked, r.json()["links"][1]


async def test_a_link_from_a_group_not_on_the_list_gets_it_from_the_pop_up(api, feeds):
    _, link = await nia_link(api, feeds)
    assert (link["group"], link["subgroupId"]) == ("自訂", None)
    found = (await api.get(f"/api/links/{link['id']}/subgroup")).json()
    guess = found["guess"]
    assert (guess["name"], guess["decidedBy"], guess["confidence"], found["onList"], found["listSize"]) == ("三明治摆烂组", "code", 1.0, None, 9)
    r = await api.post(f"/api/links/{link['id']}/subgroup",
                       json={"name": guess["name"], "pattern": guess["pattern"], "teamId": None, "languages": [guess["language"]]})
    assert r.status_code == 200, r.text
    groups = (await api.get("/api/subgroups")).json()
    tied = r.json()["links"][1]
    assert (tied["group"], tied["subgroupId"]) == ("三明治摆烂组", groups[-1]["id"])
    assert (len(groups), groups[-1]["name"], groups[-1]["source"], groups[-1]["languages"]) == (10, "三明治摆烂组", "manual", ["繁日內嵌"])
    assert groups[-1]["sample"] == link_14_titles(9)[1]


async def test_using_a_group_already_on_the_list_adds_no_second_row(api, feeds):
    _, link = await nia_link(api, feeds)
    added = (await api.post("/api/subgroups", json={"name": "三明治摆烂组", "pattern": None, "teamId": None, "languages": ["繁日內嵌"]})).json()[-1]
    found = (await api.get(f"/api/links/{link['id']}/subgroup")).json()
    assert found["onList"] == {"id": added["id"], "position": 10, "name": "三明治摆烂组", "source": "manual"}
    r = await api.post(f"/api/links/{link['id']}/subgroup", json={"subgroupId": found["onList"]["id"]})
    assert r.status_code == 200 and r.json()["links"][1]["group"] == "三明治摆烂组"
    assert len((await api.get("/api/subgroups")).json()) == 10


async def test_a_bad_name_rule_is_refused(api, feeds):
    tracked, link = await nia_link(api, feeds)
    r = await api.post(f"/api/links/{link['id']}/subgroup", json={"name": "三明治摆烂组", "pattern": "[(", "teamId": None, "languages": []})
    assert (r.status_code, r.json()["code"]) == (400, "invalid_pattern")
    assert (await api.get("/api/links/999999/subgroup")).status_code == 404
    season = (await api.get(f"/api/anime/{tracked['animeId']}")).json()["seasons"][0]
    assert season["links"][1]["group"] == "自訂" and len((await api.get("/api/subgroups")).json()) == 9


async def test_a_typed_name_with_no_rule_gets_a_rule_that_matches_the_links_titles(api, feeds):
    _, link = await nia_link(api, feeds, ADWEB_FILTER, group=None)
    r = await api.post(f"/api/links/{link['id']}/subgroup", json={"name": "ADWeb", "pattern": "", "teamId": None, "languages": []})
    assert r.status_code == 200 and r.json()["links"][1]["group"] == "ADWeb"
    added = (await api.get("/api/subgroups")).json()[-1]
    assert (added["name"], added["pattern"]) == ("ADWeb", "ADWeb")
    assert added["sample"] == "Kyouran Reijou Nia Liston S01E09 1080p WEB-DL AAC H264-ADWeb"
