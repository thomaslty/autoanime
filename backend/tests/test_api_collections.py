"""The Backfill routes, through the app, with the real engine and a local seeder."""
import asyncio
from datetime import date

import httpx
import pytest
from sqlalchemy import select, text

from app.db import SessionLocal
from app.main import create_app
from app.models import AnimeEpisode
from app.services import catalog
from app.services.tvdb import TvdbEpisode
from tests.media_helpers import SIMPLIFIED, TRADITIONAL, make_pack, make_video
from tests.test_collections import TMDB
from tests.test_pipeline import download, run_worker, settle, stack  # noqa: F401
from tests.torrent_helpers import Seeder, make_folder_torrent


@pytest.fixture
async def api(stack):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test", timeout=60) as client:
        yield client


async def show(count: int, name_zh="測試動畫"):
    async with SessionLocal() as session:
        anime = await catalog.ensure_anime(session, tmdb_id=TMDB, tvdb_id=None, name_zh=name_zh, name_original="テスト",
                                           name_en="Test Anime", year=2026)
        await catalog.ensure_season(session, anime, 1, [TvdbEpisode(1, n, f"Episode {n}", date(2026, 1, n)) for n in range(1, count + 1)],
                                    mode="manual")
        await session.commit()


def seed(stack, root, title):
    torrent, info_hash = make_folder_torrent(root)
    seeder = Seeder(torrent, root.parent)
    stack["seeders"].append(seeder)
    return seeder.magnet(info_hash, title)


async def read(api, body) -> dict:
    r = await api.post("/api/collections", json=body)
    assert r.status_code == 200, r.text
    added = r.json()
    assert added["state"] == "reading" and added["step"] == "peers"
    for _ in range(60):
        await run_worker()
        c = (await api.get(f"/api/collections/{added['id']}")).json()
        if c["state"] != "reading":
            return c
        await asyncio.sleep(0.5)
    raise AssertionError("still reading")


async def until(api, cid, done) -> dict:
    for _ in range(240):
        await run_worker()
        c = (await api.get(f"/api/collections/{cid}")).json()
        if done(c):
            return c
        await asyncio.sleep(0.25)
    raise AssertionError(f"collection stuck: {[f['state'] for f in c['files']]}")


async def test_read_plan_and_start_a_pack_then_it_lands_in_the_library(api, stack, tmp_path):
    await show(3)
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01-03]", "測試動畫", 3, seconds=4,
                     tracks=[("简体中文", "chi", SIMPLIFIED), ("繁體中文", "chi", TRADITIONAL)], zip_subs={".tc": TRADITIONAL})
    c = await read(api, {"url": seed(stack, root, "[Test] 測試動畫 [01-03][简繁内封]"), "tmdbId": TMDB, "seasonNumber": 1})
    assert c["state"] == "ready" and c["anime"]["tmdbId"] == TMDB and c["seasonEpisodes"] == 3
    # reads run one at a time: a pack with no peers waits up to 20 min in its job, and must not take every worker slot
    async with SessionLocal() as session:
        assert set((await session.scalars(text("SELECT lock FROM procrastinate_jobs WHERE task_name = 'read_collection'"))).all()) \
            == {"read_collection"}
    # read, not started: not on Downloads, so not in the sidebar's download count either
    assert (await api.get("/api/system/status")).json()["activeDownloads"] == 0
    assert [f["episode"] for f in c["files"]] == [1, 2, 3] and c["helpers"][0]["role"] == "subtitles"
    f1 = c["files"][0]
    assert all(isinstance(o["id"], str) for o in f1["options"]) and f1["pick"]["confirmed"] and f1["action"] == "convert"
    assert {q["kind"] for q in c["quickOptions"]} == {"track:zh-Hans", "track:zh-Hant", "file:zh-Hant", "picture"}
    # the quick setting picks a kind for every file; Use the suggestion puts it back
    c = (await api.patch(f"/api/collections/{c['id']}", json={"quick": {"subtitle": "track:zh-Hans"}})).json()
    assert {f["action"] for f in c["files"]} == {"convert_zh"} and c["quick"]["subtitle"] == "track:zh-Hans"
    c = (await api.patch(f"/api/collections/{c['id']}", json={"useSuggestion": True})).json()
    assert {f["action"] for f in c["files"]} == {"convert"}
    # one file by hand: the zip's .tc.ass, and ep 3 not imported
    tc = next(o["id"] for o in f1["options"] if o["from"] == "file")
    c = (await api.patch(f"/api/collections/{c['id']}", json={"files": [{"id": f1["id"], "subtitle": tc},
                                                                        {"id": c["files"][2]["id"], "skip": True}]})).json()
    assert c["files"][0]["override"] == tc and c["files"][0]["pick"]["source"] == "you" and c["files"][2]["action"] == "skip"
    assert c["counts"]["episodes"] == 2
    r = await api.post(f"/api/collections/{c['id']}/start")
    assert r.status_code == 200, r.text
    assert r.json()["state"] in ("downloading", "processing")
    assert (await api.patch(f"/api/collections/{c['id']}", json={"replaceExisting": True})).json()["code"] == "collection_started"
    rows = (await api.get("/api/downloads")).json()
    assert [(x["collectionId"], x["filesPicked"], x["filesTotal"]) for x in rows] == [(c["id"], 2, 4)]
    done = await until(api, c["id"], lambda x: x["state"] == "done")
    assert [f["state"] for f in done["files"]] == ["in_library", "in_library", "skipped"] and done["progress"] == 1
    ep = (await api.get(f"/api/anime/{done['anime']['animeId']}")).json()["seasons"][0]["episodes"][0]
    assert ep["state"] == "in_library" and ep["release"]["collectionId"] == c["id"] and ep["media"]["subtitles"]["from"] == "file"
    jobs = (await api.get("/api/jobs", params={"queue": "collection"})).json()
    assert jobs[0]["task"] == "read_collection" and jobs[0]["target"]["collectionId"] == c["id"]


async def test_start_is_refused_until_every_file_has_a_subtitle_and_an_episode_of_its_own(api, stack, tmp_path, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "llm_base_url", "")   # the AI is off: subtitles on the picture wait for you
    await show(2)
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01-02]", "測試動畫", 2, seconds=3, codec="h264", ten_bit=False)
    c = await read(api, {"url": seed(stack, root, "【喵萌奶茶屋】[測試動畫][01-02][1080p][繁日雙語]"), "tmdbId": TMDB, "seasonNumber": 1})
    cid, (f1, f2) = c["id"], c["files"]
    assert c["unresolved"] == 2 and c["suggestion"]["needsYou"] == 2 and not c["aiReadsFolders"]
    assert (f1["suggested"]["decidedBy"], f1["suggested"]["reason"], f1["action"]) == ("you", "title_only", "pick")
    start = lambda: api.post(f"/api/collections/{cid}/start")  # noqa: E731
    assert (await start()).json()["code"] == "collection_subtitles_unpicked"
    c = (await api.patch(f"/api/collections/{cid}", json={"quick": {"subtitle": "picture"}})).json()
    assert c["unresolved"] == 0 and {f["action"] for f in c["files"]} == {"rename"}
    c = (await api.patch(f"/api/collections/{cid}", json={"files": [{"id": f2["id"], "season": 1, "episode": 1}]})).json()
    assert c["conflicts"] == 2 and c["files"][1]["confirmed"]
    assert (await start()).json()["code"] == "collection_conflicts"
    await api.patch(f"/api/collections/{cid}", json={"files": [{"id": f1["id"], "skip": True}, {"id": f2["id"], "skip": True}]})
    assert (await start()).json()["code"] == "collection_nothing_to_import"
    await api.patch(f"/api/collections/{cid}", json={"files": [{"id": f1["id"], "skip": False}, {"id": f2["id"], "episode": 2}]})
    assert (await start()).status_code == 200
    done = await until(api, cid, lambda x: x["state"] == "done")
    assert [f["state"] for f in done["files"]] == ["in_library", "in_library"]


async def test_removing_a_started_collection_keeps_a_replaced_episode_in_the_library(api, stack, tmp_path):
    await show(1)
    old = tmp_path / "media" / "Test Anime" / "Season 01" / "Test Anime - S01E01.mkv"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"x")
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode))
        ep.anime_episode_state_code, ep.file_path = "in_library", str(old)
        await session.commit()
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01]", "測試動畫", 1, seconds=3, codec="h264", ten_bit=False,
                     tracks=[("繁體中文", "chi", TRADITIONAL)])
    c = await read(api, {"url": seed(stack, root, "[Test] 測試動畫 [01][繁體內封]"), "tmdbId": TMDB, "seasonNumber": 1})
    await api.patch(f"/api/collections/{c['id']}", json={"replaceExisting": True})
    assert (await api.post(f"/api/collections/{c['id']}/start")).status_code == 200
    # removed before the new file is imported: the old file is still in /media
    assert (await api.delete(f"/api/collections/{c['id']}")).json() == {"ok": True}
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode))
    assert (ep.anime_episode_state_code, ep.file_path) == ("in_library", str(old))


async def test_another_release_on_a_collection_episode_takes_it_out_of_the_collection(api, stack, tmp_path):
    from app.services import collections
    await show(1)
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01]", "測試動畫", 1, seconds=3, codec="h264", ten_bit=False,
                     tracks=[("繁體中文", "chi", TRADITIONAL)])
    c = await read(api, {"url": seed(stack, root, "[Test] 測試動畫 [01][繁體內封]"), "tmdbId": TMDB, "seasonNumber": 1})
    assert (await api.post(f"/api/collections/{c['id']}/start")).status_code == 200
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode))
    r = await api.put(f"/api/episodes/{ep.id}/release", json={"magnet": "magnet:?xt=urn:btih:" + "ab" * 20 + "&dn=[ANi] Test - 01 [CHT]"})
    assert r.status_code == 200, r.text
    async with SessionLocal() as session:
        ep = await session.get(AnimeEpisode, ep.id)
        assert await collections.source_for(session, ep) is None   # the check reads the new download, not the pack's file
    c = (await api.get(f"/api/collections/{c['id']}")).json()
    assert [f["state"] for f in c["files"]] == ["skipped"] and c["state"] == "done"   # nothing left to wait for


async def test_override_all_files_replaces_episodes_you_have(api, stack, tmp_path):
    await show(2)
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        ep.anime_episode_state_code, ep.file_path = "in_library", "/media/Test Anime/Season 01/Test Anime - S01E01.mkv"
        await session.commit()
    kept = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01-02]", "測試動畫", 2, seconds=3, codec="h264", ten_bit=False,
                     tracks=[("繁體中文", "chi", TRADITIONAL)])
    c = await read(api, {"url": seed(stack, kept, "[Test] 測試動畫 [01-02][繁體內封]"), "tmdbId": TMDB, "seasonNumber": 1})
    assert not c["replaceExisting"] and c["files"][0]["action"] == "skip_have"   # unticked: ep 1 is in the library, so skipped
    replaced = make_pack(tmp_path / "seed" / "[BD] 測試動畫 [01-02]", "測試動畫", 2, seconds=3, codec="h264", ten_bit=False,
                         tracks=[("繁體中文", "chi", TRADITIONAL)])
    form = {"url": seed(stack, replaced, "[BD] 測試動畫 [01-02][繁體內封]"), "tmdbId": TMDB, "seasonNumber": 1, "overrideAllFiles": True}
    c = await read(api, form)
    assert c["replaceExisting"] and c["files"][0]["action"] != "skip_have"     # ticked: ep 1 is replaced


async def test_the_other_errors_of_add(api, stack, tmp_path):
    await show(1)
    assert (await api.post("/api/collections", json={"url": "https://example.com/x", "tmdbId": TMDB, "seasonNumber": 1})).json()["code"] == "invalid_collection_link"
    r = await api.post("/api/collections", files={"torrentFile": ("x.torrent", b"not a torrent")}, data={"tmdbId": str(TMDB), "seasonNumber": "1"})
    assert r.json()["code"] == "invalid_torrent"
    root = make_pack(tmp_path / "seed" / "[Test] 測試動畫 [01]", "測試動畫", 1, seconds=3, codec="h264", ten_bit=False)
    magnet = seed(stack, root, "[Other] Something Else Entirely [01]")
    stack["ai"].reply = {"same": False, "confidence": 0.9, "reason": "另一部作品"}
    r = await api.post("/api/collections", json={"url": magnet, "tmdbId": TMDB, "seasonNumber": 1})
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (400, "collection_other_show", {"name": "測試動畫"})
    stack["ai"].reply = {"same": True, "confidence": 0.9, "reason": "同一部"}
    from app.services import llm
    llm._cache.clear()   # the first verdict is remembered per show and title
    first = (await api.post("/api/collections", json={"url": magnet, "tmdbId": TMDB, "seasonNumber": 1})).json()
    again = await api.post("/api/collections", json={"url": magnet, "tmdbId": TMDB, "seasonNumber": 1})
    assert (again.status_code, again.json()["code"], again.json()["detail"]) == (409, "collection_exists", {"id": first["id"]})
    listed = (await api.get("/api/collections", params={"tmdbId": TMDB, "seasonNumber": 1})).json()
    assert [x["id"] for x in listed] == [first["id"]]
    assert (await api.delete(f"/api/collections/{first['id']}")).json() == {"ok": True}
    assert (await api.get(f"/api/collections/{first['id']}")).status_code == 404
    # its read job stays on Job queues, named by the removed collection's number instead of a blank title
    jobs = (await api.get("/api/jobs", params={"queue": "collection"})).json()
    assert [j["target"]["title"] for j in jobs if j["task"] == "read_collection"] == [f"#{first['id']}"]


async def test_a_late_track_fails_the_check_and_use_the_better_one_lands_it(api, stack, tmp_path):
    await show(2)
    root = tmp_path / "seed" / "[Test] 測試動畫 [01-02]"
    # the 繁 track inside the mkv is 1.5 s late; the zip's .tc.ass is on time
    make_pack(root, "測試動畫", 2, seconds=7, tracks=[("繁體中文", "chi", TRADITIONAL)], late=1.5, zip_subs={".tc": TRADITIONAL})
    c = await read(api, {"url": seed(stack, root, "[Test] 測試動畫 [01-02][繁體内封]"), "tmdbId": TMDB, "seasonNumber": 1})
    assert c["files"][0]["pick"]["id"] == next(o["id"] for o in c["files"][0]["options"] if o["from"] == "track")
    await api.post(f"/api/collections/{c['id']}/start")
    c = await until(api, c["id"], lambda x: all(f["state"] == "check_failed" for f in x["files"]))
    f1, f2 = c["files"]
    assert f1["check"]["sync"]["ok"] is False and f1["check"]["sync"]["offset"] == pytest.approx(1.5, abs=0.11)
    better = f1["check"]["better"]
    assert better["id"] == next(o["id"] for o in f1["options"] if o["from"] == "file") and better["match"] >= 0.9
    assert c["counts"]["checkFailed"] == 2
    await api.post(f"/api/collections/{c['id']}/files/{f1['id']}/subtitle", json={"subtitle": better["id"]})
    r = await api.post(f"/api/collections/{c['id']}/files/{f2['id']}/keep")
    assert r.status_code == 200, r.text
    done = await until(api, c["id"], lambda x: x["state"] == "done")
    assert [f["state"] for f in done["files"]] == ["in_library", "in_library"]
    assert done["files"][0]["check"]["sync"]["ok"] is True and done["files"][1]["kept"] is True


async def test_a_raw_episode_is_kept_through_the_episode_route(api, stack):
    stack["ai"].reply = {"seen": False, "traditional": False, "confidence": 0.9, "reason": "沒有字幕"}
    video = make_video(stack["tmp"] / "raw.mp4", seconds=3, codec="h264", ten_bit=False)
    ep = await settle(await download(stack, "[Ohys-Raws] Test Anime - 01 (BS11 1280x720 x264 AAC)", video))
    assert ep.anime_episode_state_code == "needs_review"
    assert (await api.post(f"/api/episodes/{ep.id}/media/retry")).json()["state"] == "checking"
    ep = await settle(ep.id)
    r = await api.post(f"/api/episodes/{ep.id}/media/keep")
    assert r.json()["state"] == "importing"
    assert (await settle(ep.id, ("in_library",))).anime_episode_state_code == "in_library"


async def test_the_media_tools_test(api, stack):
    out = (await api.post("/api/settings/test-media")).json()
    assert out["ffmpeg"]["ok"] and set(out["ffmpeg"]["has"]) == {"libx264", "libass", "subtitles"}
    assert out["zhconvert"] == {"ok": True, "latencyMs": out["zhconvert"]["latencyMs"], "dict": "dict-test-r1"}
    media = (await api.get("/api/settings")).json()["media"]
    assert media["font"]["name"] == "GenSenRounded2 TW R" and media["zhconvert"]["converter"] == "Taiwan"
