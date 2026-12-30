"""Settings → One-time fixes: the episodes AutoAnime made that Jellyfin could not read, repaired show by show."""
from datetime import date, datetime, timezone

import httpx
import pytest
from sqlalchemy import select

from app import queue
from app.config import get_settings
from app.db import SessionLocal
from app.main import create_app
from app.models import AnimeEpisode, AnimeSeasonRelease, Collection, CollectionFile
from app.services import catalog
from app.services.tvdb import TvdbEpisode
from tests.jellyfin_server import ANIME, KEY, JellyfinServer

NIA = "Nia Liston - The Merciless Maiden (2026) [tvdb-473000]"
OVERGEARED = "Overgeared (2026) [tvdb-478752]"
FIXES = "/api/settings/one-time-fixes"


@pytest.fixture
async def jf(monkeypatch, db):
    server = JellyfinServer()
    monkeypatch.setattr(get_settings(), "jellyfin_url", server.url)
    monkeypatch.setattr(get_settings(), "jellyfin_api_key", KEY)
    monkeypatch.setattr(queue, "FIX_LOOK_SECONDS", 0.01)
    monkeypatch.setattr(queue, "FIX_LIMIT_SECONDS", 0.3)
    db.execute(f"UPDATE app_setting SET jellyfin_library_id = '{ANIME}'")
    yield server
    server.close()


@pytest.fixture
async def api(jf):
    async with queue.proc_app.open_async():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
            yield client


async def work():
    await queue.proc_app.run_worker_async(queues=queue.QUEUES, wait=False, install_signal_handlers=False, listen_notify=False)


def path(folder: str, n: int, root: str = "/data/anime") -> str:
    return f"{root}/{folder}/Season 01/{folder.split(' (')[0]} - S01E{n:02d} - Name {n} WEBRip-1080p.mp4"


def unread(folder: str, n: int) -> tuple:
    """What Jellyfin keeps of a file it did not read: no numbers, and the file's name as the title."""
    return path(folder, n), None, None, f"{folder.split(' (')[0]} - S01E{n:02d} - Name {n} WEBRip"


async def made_by_autoanime(folder: str, tmdb_id: int, numbers: list[int], backfill: bool = False) -> None:
    """Episodes in /media that AutoAnime downloaded: each from its release, or all from one Backfill."""
    async with SessionLocal() as session:
        anime = await catalog.ensure_anime(session, tmdb_id=tmdb_id, tvdb_id=tmdb_id, name_zh=folder, name_original=folder,
                                           name_en=folder.split(" (")[0], year=2026, folder=f"/media/{folder}")
        season = await catalog.ensure_season(session, anime, 1, [TvdbEpisode(1, n, f"Name {n}", date(2026, 10, n)) for n in range(1, 13)],
                                             mode="manual")
        await session.flush()
        episodes = {e.episode_number: e for e in (await session.scalars(
            select(AnimeEpisode).where(AnimeEpisode.anime_season_id == season.id))).all()}

        def release(n: int) -> AnimeSeasonRelease:
            return AnimeSeasonRelease(anime_season_id=season.id, release_source_code="rss", title=f"{folder} {n}",
                                      info_hash=f"{tmdb_id:030d}{n:010d}", published_time=datetime.now(timezone.utc))
        pack = None
        if backfill:
            session.add(rel := release(0))
            await session.flush()
            pack = Collection(anime_season_release_id=rel.id, collection_state_code="done", season_decision_maker_code="you",
                              season_confidence=1)
            session.add(pack)
            await session.flush()
        for n in numbers:
            episodes[n].file_path, episodes[n].anime_episode_state_code = path(folder, n, "/media"), "in_library"
            if pack:
                session.add(CollectionFile(collection_id=pack.id, file_index=n, path=f"{n}.mkv", size_bytes=1, episode_number=n,
                                           collection_file_role_code="episode", collection_file_state_code="in_library",
                                           anime_episode_id=episodes[n].id))
            else:
                session.add(rel := release(n))
                await session.flush()
                episodes[n].anime_season_release_id = rel.id
        await session.commit()


async def nia(jf):
    """Episode 11 is read and its title edited by hand, 10 has only its title wrong, 12 was not read at all."""
    await made_by_autoanime(NIA, 473000, [10, 11, 12])
    jf.show("nia", "亂世千金倪亞", {
        "nia10": (path(NIA, 10), 1, 10, "Nia Liston - The Merciless Maiden - S01E10 - Name 10 WEBRip"),
        "nia11": (path(NIA, 11), 1, 11, "my own title"),
        "nia12": unread(NIA, 12)})
    jf.titles |= {"nia10": (1, 10, "公主和狗狗都在跑"), "nia11": (1, 11, "穿泳裝闖地下城"), "nia12": (1, 12, "冒險家出道")}


async def overgeared(jf):
    """A Backfill of a show Jellyfin never identified."""
    await made_by_autoanime(OVERGEARED, 478752, [1, 2], backfill=True)
    jf.show("over", "Overgeared (2026) [tvdb-478752]", {"over1": unread(OVERGEARED, 1), "over2": unread(OVERGEARED, 2)}, known=False)
    jf.titles |= {"over1": (1, 1, "裝備仔"), "over2": (1, 2, "滿足")}


async def one(api) -> dict:
    [fix] = (await api.get(FIXES)).json()
    return fix


async def test_settings_counts_the_episodes_jellyfin_could_not_read(api, jf):
    await nia(jf)
    await overgeared(jf)
    fix = await one(api)
    assert (fix["id"], fix["state"], fix["brokenEpisodes"], fix["brokenShows"]) == ("jellyfin", "idle", 4, 2)
    assert jf.full_refreshes() == []


async def test_a_file_autoanime_did_not_make_is_left_alone(api, jf):
    folder = "Detective Conan (1996) [tvdb-72454]"
    jf.show("conan", "名偵探柯南", {"conan1": unread(folder, 1)})
    assert (await one(api))["brokenEpisodes"] == 0
    assert (await api.post(f"{FIXES}/jellyfin")).status_code == 200
    await work()
    assert jf.full_refreshes() == []


async def test_fix_repairs_every_show_and_keeps_a_title_you_edited(api, jf):
    await nia(jf)
    await overgeared(jf)
    fix = (await api.post(f"{FIXES}/jellyfin")).json()
    assert (fix["state"], fix["episodes"], fix["doneEpisodes"], fix["shows"]) == ("running", 4, 0, 2)
    await work()
    fix = await one(api)
    assert (fix["state"], fix["episodes"], fix["doneEpisodes"], fix["brokenEpisodes"]) == ("done", 4, 4, 0) and fix["finishedAt"]
    assert sorted(jf.full_refreshes()) == ["nia10", "nia12", "over"]  # a known show by episode, a new one as a whole
    assert jf.items["nia12"]["Name"] == "冒險家出道" and jf.items["nia11"]["Name"] == "my own title"
    assert not [i for i in jf.items.values() if i["Name"] == "Season Unknown"]


async def test_a_second_press_starts_nothing(api, jf):
    await nia(jf)
    await api.post(f"{FIXES}/jellyfin")
    fix = (await api.post(f"{FIXES}/jellyfin")).json()
    assert (fix["state"], fix["episodes"]) == ("running", 2)
    assert len(list(await queue.proc_app.job_manager.list_jobs_async(task="fix_jellyfin_show"))) == 1


async def test_a_show_that_stays_broken_is_named_and_the_others_go_on(api, jf):
    await nia(jf)
    await overgeared(jf)
    del jf.titles["nia12"]
    await api.post(f"{FIXES}/jellyfin")
    await work()
    fix = await one(api)
    assert (fix["state"], fix["episodes"], fix["doneEpisodes"], fix["failedShows"]) == ("failed", 4, 2, ["亂世千金倪亞"])
    assert fix["brokenEpisodes"] == 1
    jf.titles["nia12"] = (1, 12, "冒險家出道")
    assert (await api.post(f"{FIXES}/jellyfin")).json()["episodes"] == 1  # Try again takes only what is left
    await work()
    assert (await one(api))["state"] == "done"


async def test_an_episode_no_site_has_a_title_for_counts_as_read_again(api, jf):
    """A Wild Last Boss Appeared! S02: TMDB has the show as one season, so Jellyfin finds no title and keeps the file's name."""
    await nia(jf)
    jf.titles["nia10"] = (1, 10, None)
    await api.post(f"{FIXES}/jellyfin")
    await work()
    fix = await one(api)
    assert (fix["state"], fix["doneEpisodes"], fix["brokenEpisodes"], fix["untitledEpisodes"]) == ("done", 2, 0, 1)
    jf.titles["nia10"] = (1, 10, "公主和狗狗都在跑")  # a site has it now: Look again takes only that one
    assert (await api.post(f"{FIXES}/jellyfin")).json()["episodes"] == 1
    await work()
    fix = await one(api)
    assert (fix["state"], fix["untitledEpisodes"]) == ("done", 0) and jf.items["nia10"]["Name"] == "公主和狗狗都在跑"


async def test_a_show_jellyfin_still_cannot_identify_is_not_called_fixed(api, jf):
    await overgeared(jf)
    jf.sites_answer = False
    jf.titles |= {"over1": (1, 1, None), "over2": (1, 2, None)}
    await api.post(f"{FIXES}/jellyfin")
    await work()
    fix = await one(api)
    assert (fix["state"], fix["failedShows"], fix["brokenEpisodes"]) == ("failed", ["Overgeared (2026) [tvdb-478752]"], 2)


async def test_an_episode_of_a_season_no_site_knows_keeps_its_number(api, jf):
    """Jellyfin's Replace all metadata takes the episode number away when no site knows the episode."""
    await nia(jf)
    jf.titles["nia10"] = jf.titles["nia12"] = (1, None, None)
    await api.post(f"{FIXES}/jellyfin")
    await work()
    fix = await one(api)
    assert (fix["state"], fix["brokenEpisodes"], fix["untitledEpisodes"]) == ("done", 0, 2)
    assert [(jf.items[i]["ParentIndexNumber"], jf.items[i]["IndexNumber"]) for i in ("nia10", "nia12")] == [(1, 10), (1, 12)]


async def test_an_episode_that_loses_its_season_after_the_fix_counts_as_broken_again(api, jf):
    await nia(jf)
    await api.post(f"{FIXES}/jellyfin")
    await work()
    jf.items["nia12"] |= {"ParentIndexNumber": None, "IndexNumber": None}
    assert (await one(api))["brokenEpisodes"] == 1


async def test_a_show_cut_off_by_a_restart_goes_on_by_itself(api, jf, db):
    await nia(jf)
    await api.post(f"{FIXES}/jellyfin")
    db.execute("UPDATE procrastinate_jobs SET status = 'doing' WHERE task_name = 'fix_jellyfin_show'")  # its process died
    assert (await one(api))["state"] == "running" and (await one(api))["current"] == "亂世千金倪亞"
    await queue.retry_stalled_jobs()
    await work()
    assert (await one(api))["state"] == "done"


async def test_jellyfin_down_is_said_and_a_show_waits_for_it(api, jf):
    await nia(jf)
    await api.post(f"{FIXES}/jellyfin")
    jf.answer = 503
    await work()
    assert (await one(api))["state"] == "running"  # tried again later, like every job
    jf.answer = None


async def test_status_without_an_answer_from_jellyfin_carries_the_error(api, jf):
    jf.answer = 503
    fix = await one(api)
    assert fix["error"] == {"code": "jellyfin_unreachable", "detail": {"status": 503}} and fix["brokenEpisodes"] is None
    r = await api.post(f"{FIXES}/jellyfin")
    assert r.status_code == 502 and r.json()["code"] == "jellyfin_unreachable"


async def test_no_library_picked_is_said(api, jf, db):
    db.execute("UPDATE app_setting SET jellyfin_library_id = NULL")
    assert (await one(api))["error"]["code"] == "jellyfin_no_library"
    r = await api.post(f"{FIXES}/jellyfin")
    assert r.status_code == 400 and r.json()["code"] == "jellyfin_no_library"


async def test_the_job_queue_page_names_the_show(api, jf):
    await nia(jf)
    await api.post(f"{FIXES}/jellyfin")
    [job] = (await api.get("/api/jobs")).json()
    assert job["task"] == "fix_jellyfin_show" and job["target"]["title"] == "亂世千金倪亞"
