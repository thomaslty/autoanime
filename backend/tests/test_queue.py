import asyncio
import errno
import hashlib
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from app import queue
from app.config import get_settings
from app.db import SessionLocal
from app.main import create_app
from app.models import (Anime, AnimeEpisode, AnimeEpisodeEvent, AnimeSeason, AnimeSeasonLink, AnimeSeasonRelease, StorageOutage,
                        Torrent)
from app.services import catalog, downloads, library, migration, pipeline, storage, tmdb, tvdb
from app.services.engine import engine
from app.services.tvdb import TvdbEpisode
from tests.feed_server import FeedServer, rss
from tests.jellyfin_server import ANIME, KEY, JellyfinServer
from tests.media_helpers import make_video
from tests.test_migration import FakeSonarr
from tests.torrent_helpers import Seeder, make_torrent

TITLE = "[ANi]  測試動畫 - 01 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]"


@pytest.fixture
async def stack(tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "library_dir", tmp_path / "media")
    monkeypatch.setattr(s, "downloads_dir", tmp_path / "downloads")
    (tmp_path / "media").mkdir()
    (tmp_path / "downloads").mkdir()  # the share is always there; tick_storage would read a missing one as lost
    monkeypatch.setattr(s, "llm_base_url", "")  # the AI is off: an ANi [CHT] H.264 file needs no look
    # a real H.264 8-bit file: the [CHT] title says its Traditional subtitles are on the picture, so it goes straight in
    video = make_video(tmp_path / "ani.mp4", seconds=3, codec="h264", ten_bit=False)
    torrent, info_hash = make_torrent(tmp_path / "seed", TITLE.strip() + ".mp4", content=video)
    seeder = Seeder(torrent, tmp_path / "seed")
    feeds = FeedServer()
    feeds.feeds["/rss.xml"] = rss([(TITLE, seeder.magnet(info_hash, "ep1"))])
    await downloads.start(interface="127.0.0.1", dht=False, listen_port=0)
    async with queue.proc_app.open_async():
        yield feeds
    await asyncio.to_thread(downloads.stop)
    feeds.close()
    seeder.close()


async def show(url):
    async with SessionLocal() as session:
        anime = await catalog.ensure_anime(session, tmdb_id=999001, tvdb_id=999001, name_zh="測試動畫", name_original="テストアニメ",
                                           name_en="Test Anime", year=2026)
        season = await catalog.ensure_season(session, anime, 1, [TvdbEpisode(1, 1, "The Beginning", date(2026, 10, 4)),
                                                                  TvdbEpisode(1, 2, None, date(2099, 1, 1))])
        link = AnimeSeasonLink(anime_season_id=season.id, position=1, url=url, keyword="ani 測試",
                               episode_filter="測試動畫 - :ep: [1080P]:*:")
        session.add(link)
        await session.commit()
        return link.id, anime.library_folder


async def run_worker():
    await queue.proc_app.run_worker_async(queues=queue.QUEUES, wait=False, install_signal_handlers=False, listen_notify=False)


async def test_fetch_match_download_import_chain(stack, tmp_path):
    link_id, folder = await show(stack.url("/rss.xml"))
    await queue.defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
    await run_worker()
    for _ in range(200):
        async with SessionLocal() as session:
            ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        if ep.anime_episode_state_code in ("importing", "in_library"):
            break
        await asyncio.sleep(0.25)
    await run_worker()
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        torrents = (await session.scalars(select(Torrent))).all()
    expected = f"{folder}/Season 01/Test Anime - S01E01 - The Beginning WEBDL-1080p.mp4"
    assert ep.anime_episode_state_code == "in_library" and ep.file_path == expected
    assert (tmp_path / "media").joinpath(expected.split("/media/", 1)[1]).is_file()
    assert len(torrents) == 1 and torrents[0].torrent_state_code == "seeding"


async def test_failing_feed_records_the_error_and_is_retried(stack):
    stack.status["/down.xml"] = 503
    link_id, _ = await show(stack.url("/down.xml"))
    job_id = await queue.defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
    await run_worker()
    async with SessionLocal() as session:
        link = await session.get(AnimeSeasonLink, link_id)
    assert (link.error_reason_code, link.error_http_status_number) == ("feed_http_error", 503)
    job = list(await queue.proc_app.job_manager.list_jobs_async(id=job_id))[0]
    assert job.status == "todo" and job.attempts == 1 and job.scheduled_at > queue.now()
    assert queue.job_errors[job_id]["detail"]["status"] == 503


async def test_a_job_left_doing_by_a_dead_process_runs_once_after_restart(stack, db):
    link_id, _ = await show(stack.url("/rss.xml"))
    job_id = await queue.defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
    worker = db.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now() - interval '10 minutes') RETURNING id").fetchone()[0]
    db.execute("UPDATE procrastinate_jobs SET status = 'doing', worker_id = %s WHERE id = %s", (worker, job_id))
    assert await queue.retry_stalled_jobs() == 1
    await run_worker()
    job = list(await queue.proc_app.job_manager.list_jobs_async(id=job_id))[0]
    assert job.status == "succeeded"
    async with SessionLocal() as session:
        assert await session.scalar(select(func.count()).select_from(Torrent)) <= 1


async def test_library_offline_marks_nothing_removed(stack, tmp_path, monkeypatch):
    link_id, folder = await show(stack.url("/rss.xml"))
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        ep.anime_episode_state_code, ep.file_path = "in_library", f"{folder}/Season 01/x.mp4"
        await session.commit()
    monkeypatch.setattr(get_settings(), "library_dir", tmp_path / "unmounted")
    assert await queue.reconcile_library() == 0
    monkeypatch.setattr(get_settings(), "library_dir", tmp_path / "media")
    (tmp_path / "media" / "other").mkdir()
    assert await queue.reconcile_library() == 1


async def test_the_resume_data_saved_at_shutdown_is_in_the_database_when_stop_returns(stack, monkeypatch):
    link_id, _ = await show(stack.url("/rss.xml"))
    async with SessionLocal() as session:
        link = await session.get(AnimeSeasonLink, link_id)
        release = AnimeSeasonRelease(anime_season_id=link.anime_season_id, release_source_code="rss", title=TITLE,
                                     info_hash="a" * 40, published_time=datetime.now(UTC))
        session.add(release)
        await session.flush()
        torrent = Torrent(anime_season_release_id=release.id, torrent_state_code="downloading", save_path="/downloads",
                          fastresume=b"older save")
        session.add(torrent)
        await session.commit()
        torrent_id = torrent.id
    # The engine hands over its last resume data from its own thread while it stops.
    with monkeypatch.context() as m:  # only here: the fixture stops the real engine, or the next test's has two threads reading it
        m.setattr(engine, "stop", lambda: downloads.on_resume_data(torrent_id, b"saved at shutdown"))
        await asyncio.to_thread(downloads.stop)
    # Then the app's event loop closes, which cancels any save still running.
    for task in asyncio.all_tasks():
        if task.get_coro().__name__ == "_save_resume":
            task.cancel()
    async with SessionLocal() as session:
        assert (await session.get(Torrent, torrent_id)).fastresume == b"saved at shutdown"


async def until_queued(link_id):
    """The release is chosen and its download waits: what you have was seen, so /media may go away from here on."""
    await queue.defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
    await queue.proc_app.run_worker_async(queues=["fetch", "match"], wait=False, install_signal_handlers=False, listen_notify=False)
    assert (await _episode_1()).anime_episode_state_code == "queued"


async def download_until_importing(stack, when_queued=lambda: None):
    link_id, folder = await show(stack.url("/rss.xml"))
    await until_queued(link_id)
    when_queued()
    for _ in range(200):
        await run_worker()
        async with SessionLocal() as session:
            ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        if ep.anime_episode_state_code in ("importing", "in_library"):
            return ep, folder
        await asyncio.sleep(0.25)
    raise AssertionError(f"episode 1 stuck at {ep.anime_episode_state_code}")


async def test_an_import_never_copies_into_an_empty_library_while_the_database_has_files(stack, tmp_path):
    link_id, folder = await show(stack.url("/rss.xml"))
    await until_queued(link_id)
    async with SessionLocal() as session:
        ep2 = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 2))
        ep2.anime_episode_state_code, ep2.file_path = "in_library", f"{folder}/Season 01/ep2.mp4"
        await session.commit()
    for _ in range(200):
        await run_worker()
        async with SessionLocal() as session:
            ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        if ep.anime_episode_state_code not in ("wanted", "queued", "downloading", "checking"):
            break
        await asyncio.sleep(0.25)
    assert ep.anime_episode_state_code == "importing", (ep.anime_episode_state_code, queue.job_errors)
    assert list((tmp_path / "media").iterdir()) == []  # the unmounted share stays empty


async def test_the_copy_into_the_library_leaves_the_app_answering(stack, monkeypatch):
    original = library.copy_in
    ticks, during_copy = 0, []

    def slow_copy(source, dest):
        before = ticks
        time.sleep(1)
        during_copy.append(ticks - before)
        return original(source, dest)

    monkeypatch.setattr(library, "copy_in", slow_copy)

    async def ticker():
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.05)

    running = asyncio.create_task(ticker())
    try:
        ep, _ = await download_until_importing(stack)
        for _ in range(20):
            if during_copy:
                break
            await run_worker()
    finally:
        running.cancel()
    assert during_copy and during_copy[0] >= 10  # a 1-second copy on the event loop would allow 0


async def test_an_aired_episode_with_a_release_downloads_in_auto_mode(stack):
    link_id, _ = await show(stack.url("/rss.xml"))
    async with SessionLocal() as session:
        link = await session.get(AnimeSeasonLink, link_id)
        season = await session.get(AnimeSeason, link.anime_season_id)
        season.download_mode_code = "auto"
        ep2 = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 2))
        release = AnimeSeasonRelease(anime_season_id=season.id, anime_season_link_id=link.id, anime_episode_id=ep2.id,
                                     release_source_code="rss", title=TITLE.replace(" 01 ", " 02 "), info_hash="b" * 40,
                                     published_time=datetime.now(UTC))
        session.add(release)
        await session.flush()
        ep2.anime_season_release_id, ep2.air_date = release.id, date.today()  # posted the night before its air date
        await session.commit()
        ep2_id = ep2.id
    await queue.tick_aired(timestamp=0)
    async with SessionLocal() as session:
        assert (await session.get(AnimeEpisode, ep2_id)).anime_episode_state_code == "queued"
    jobs = list(await queue.proc_app.job_manager.list_jobs_async(task="download_episode"))
    assert [j.task_kwargs["episode_id"] for j in jobs] == [ep2_id]


async def test_a_season_whose_only_waiting_episode_was_removed_is_still_fetched(stack):
    link_id, _ = await show(stack.url("/rss.xml"))
    async with SessionLocal() as session:
        for ep in (await session.scalars(select(AnimeEpisode))).all():
            ep.anime_episode_state_code = "removed" if ep.episode_number == 1 else "skipped"
        await session.commit()
    assert await queue.tick_feeds(timestamp=0) == 1
    jobs = list(await queue.proc_app.job_manager.list_jobs_async(task="fetch_feed"))
    assert [j.task_kwargs["link_id"] for j in jobs] == [link_id]


async def test_download_again_on_a_removed_episode_whose_torrent_still_seeds_checks_the_copy_again(stack):
    link_id, _ = await show(stack.url("/rss.xml"))
    async with SessionLocal() as session:
        link = await session.get(AnimeSeasonLink, link_id)
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        seeding = AnimeSeasonRelease(anime_season_id=link.anime_season_id, release_source_code="rss", title=TITLE,
                                     info_hash="c" * 40, magnet_uri="magnet:?xt=urn:btih:" + "c" * 40, published_time=datetime.now(UTC))
        session.add(seeding)
        await session.flush()
        t = Torrent(anime_season_release_id=seeding.id, torrent_state_code="seeding", save_path="/downloads")
        session.add(t)
        ep.anime_season_release_id, ep.anime_episode_state_code = seeding.id, "removed"
        await session.commit()
        await downloads.start_download(session, ep)
        assert ep.anime_episode_state_code == "checking"
        episode_id = ep.id
    jobs = list(await queue.proc_app.job_manager.list_jobs_async(task="check_media"))
    assert [j.task_kwargs["episode_id"] for j in jobs] == [episode_id]


async def test_download_again_after_seeding_ended_starts_a_fresh_torrent(stack):
    link_id, _ = await show(stack.url("/rss.xml"))
    async with SessionLocal() as session:
        link = await session.get(AnimeSeasonLink, link_id)
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        release = AnimeSeasonRelease(anime_season_id=link.anime_season_id, release_source_code="rss", title=TITLE,
                                     info_hash="d" * 40, magnet_uri="magnet:?xt=urn:btih:" + "d" * 40, published_time=datetime.now(UTC))
        session.add(release)
        await session.flush()
        old = Torrent(anime_season_release_id=release.id, torrent_state_code="finished", save_path="/downloads", copy_deleted=True)
        session.add(old)
        ep.anime_season_release_id, ep.anime_episode_state_code = release.id, "removed"
        await session.commit()
        old_id = old.id
        fresh = await downloads.start_download(session, ep)
        assert fresh.id != old_id and fresh.torrent_state_code == "metadata"
        assert ep.anime_episode_state_code == "downloading"
        assert await session.get(Torrent, old_id) is None


async def test_a_job_left_doing_by_a_crashed_process_comes_back_within_a_minute(stack, db):
    link_id, _ = await show(stack.url("/rss.xml"))
    job_id = await queue.defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
    worker = db.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now() - interval '40 seconds') RETURNING id").fetchone()[0]
    db.execute("UPDATE procrastinate_jobs SET status = 'doing', worker_id = %s WHERE id = %s", (worker, job_id))
    assert await queue.tick_stalled(timestamp=0) == 1
    job = list(await queue.proc_app.job_manager.list_jobs_async(id=job_id))[0]
    assert job.status == "todo"


async def test_a_release_switched_during_the_copy_keeps_the_old_file_out_of_the_library(stack, db, tmp_path, monkeypatch):
    original = library.copy_in
    copied = []

    def copy_while_the_user_switches(source, dest):
        # The user picks another release while this file is still copying.
        db.execute("UPDATE anime_episode SET anime_season_release_id = NULL, anime_episode_state_code = 'wanted' WHERE episode_number = 1")
        copied.append(dest)
        return original(source, dest)

    monkeypatch.setattr(library, "copy_in", copy_while_the_user_switches)
    link_id, _ = await show(stack.url("/rss.xml"))
    await queue.defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
    for _ in range(200):
        await run_worker()
        if copied:
            break
        await asyncio.sleep(0.25)
    await run_worker()
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
    assert copied and ep.anime_episode_state_code == "wanted" and ep.file_path is None
    assert not copied[0].exists()


async def test_an_import_reloads_the_picked_jellyfin_library_once(stack, db, monkeypatch):
    jf = JellyfinServer()
    monkeypatch.setattr(get_settings(), "jellyfin_url", jf.url)
    monkeypatch.setattr(get_settings(), "jellyfin_api_key", KEY)
    monkeypatch.setattr(queue, "last_jellyfin_reload", None)
    db.execute(f"UPDATE app_setting SET jellyfin_library_id = '{ANIME}'")
    try:
        link_id, _ = await show(stack.url("/rss.xml"))
        await queue.defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
        await run_worker()
        for _ in range(200):
            async with SessionLocal() as session:
                ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
            if ep.anime_episode_state_code in ("importing", "in_library"):
                break
            await asyncio.sleep(0.25)
        await run_worker()
        await run_worker()
        async with SessionLocal() as session:
            ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        assert ep.anime_episode_state_code == "in_library"
        assert jf.refreshes(ANIME) == 1
    finally:
        jf.close()


SHOW_FOLDER = "Test Anime (2026) [tvdb-999001]"


def ani(n: int) -> str:
    return f"[ANi] 測試動畫 - {n:02d} [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]"


async def sonarr_then_track(stack, tmp_path, monkeypatch, sonarr_files: set[int], on_disk: set[int]):
    """Sonarr has a show of 12 aired episodes and lists a file for each one in `sonarr_files`; /media holds a file for
    each one in `on_disk`, under the very name AutoAnime gives a download of that episode. The first start imports
    Sonarr, then you track the show in auto with Backfill (12 releases, each a real torrent), and every job runs until
    no episode is still on its way. Returns {episode: its name in the library}, {episode: the bytes on disk before}."""
    s = get_settings()
    folder = s.library_dir / SHOW_FOLDER
    tv = [TvdbEpisode(1, n, f"Episode {n}", date(2026, 1, 4) + timedelta(days=7 * (n - 1))) for n in range(1, 13)]
    names = {n: library.episode_path(str(folder), 1, [n], [f"Episode {n}"], library.quality_of(ani(n)), ".mp4") for n in range(1, 13)}
    before = {}
    for n in sorted(on_disk):
        names[n].parent.mkdir(parents=True, exist_ok=True)
        names[n].write_bytes(f"my own copy of episode {n}".encode())
        before[n] = names[n].read_bytes()

    path = f"/tv/{SHOW_FOLDER}"
    sonarr = FakeSonarr(
        [{"id": 1, "title": "Test Anime", "tvdbId": 999001, "tmdbId": 999001, "year": 2026, "path": path, "status": "continuing",
          "seasons": [{"seasonNumber": 1, "monitored": True}], "statistics": {"episodeFileCount": len(sonarr_files)}}],
        {1: [{"id": n, "seriesId": 1, "seasonNumber": 1, "episodeNumber": n, "title": e.title, "airDate": str(e.air_date),
              "hasFile": n in sonarr_files, "monitored": True, "episodeFileId": 100 + n if n in sonarr_files else 0}
             for n, e in enumerate(tv, 1)]},
        {1: [{"id": 100 + n, "seriesId": 1, "seasonNumber": 1, "path": f"{path}/Season 01/{names[n].name}",
              "relativePath": f"Season 01/{names[n].name}", "size": len(before[n])} for n in sorted(sonarr_files)]})

    async def details(tmdb_id):
        return tmdb.TmdbShow(tmdb_id=tmdb_id, name_zh="測試動畫", name_original="テストアニメ", name_en="Test Anime", first_air_year=2026,
                             first_air_date="2026-01-04", overview="", poster_url=None, animation=True, tvdb_id=999001)

    async def series(tvdb_id):
        return tvdb.TvdbSeries(tvdb_id=tvdb_id, name="テストアニメ", name_en="Test Anime", name_zhtw="測試動畫", year=2026,
                               status="continuing", episodes=tv)

    monkeypatch.setattr(tmdb, "details", details)
    monkeypatch.setattr(tvdb, "series", series)
    monkeypatch.setattr(s, "migrate_sonarr_url", sonarr.url)
    monkeypatch.setattr(s, "migrate_sonarr_api_key", "key")
    try:
        await migration.import_sonarr()
    finally:
        sonarr.close()

    seeders, items = [], []
    for n in range(1, 13):
        torrent, info_hash = make_torrent(tmp_path / "seeds", ani(n) + ".mp4", content=tmp_path / "ani.mp4")
        seeders.append(Seeder(torrent, tmp_path / "seeds"))
        items.append((ani(n), seeders[-1].magnet(info_hash, f"ep{n}")))
    stack.feeds["/rss.xml"] = rss(items)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as api:
            r = await api.post("/api/anime", json={
                "tmdbId": 999001, "seasonNumber": 1, "mode": "auto", "backfill": True,
                "link": {"url": stack.url("/rss.xml"), "keyword": "ani 測試", "group": "ANi", "teamId": None,
                         "filter": "測試動畫 - :ep: [1080P]:*:"}})
            assert r.status_code == 200, r.text
        for _ in range(600):
            await run_worker()
            async with SessionLocal() as session:
                states = dict((await session.execute(select(AnimeEpisode.episode_number, AnimeEpisode.anime_episode_state_code))).all())
            if not set(states.values()) & {"wanted", "queued", "downloading", "checking", "waiting_convert", "converting", "importing"}:
                break
            await asyncio.sleep(0.25)
    finally:
        for seeder in seeders:
            seeder.close()
    return names, before


async def episodes() -> dict[int, AnimeEpisode]:
    async with SessionLocal() as session:
        return {e.episode_number: e for e in (await session.scalars(select(AnimeEpisode))).all()}


async def test_auto_after_the_sonarr_import_downloads_only_the_episodes_without_a_file_and_never_touches_yours(stack, tmp_path, monkeypatch):
    names, before = await sonarr_then_track(stack, tmp_path, monkeypatch, sonarr_files={1, 2, 3, 4, 5}, on_disk={1, 2, 3, 4, 5})
    eps = await episodes()
    assert {n: e.anime_episode_state_code for n, e in eps.items()} == {n: "in_library" for n in range(1, 13)}
    for n in range(1, 6):
        assert eps[n].file_path == str(names[n]) and names[n].read_bytes() == before[n], f"episode {n}: your file was touched"
        assert eps[n].anime_season_release_id is None, f"episode {n} got a release"
    for n in range(6, 13):
        assert eps[n].file_path == str(names[n]) and names[n].read_bytes() == (tmp_path / "ani.mp4").read_bytes()
    async with SessionLocal() as session:
        assert await session.scalar(select(func.count()).select_from(Torrent)) == 7


async def test_a_download_never_replaces_a_file_the_library_already_has_under_its_name(stack, tmp_path, monkeypatch):
    # episode 6's file is in the show's folder, but Sonarr never listed it: the episode is wanted and downloads
    names, before = await sonarr_then_track(stack, tmp_path, monkeypatch, sonarr_files={1, 2, 3, 4, 5}, on_disk={1, 2, 3, 4, 5, 6})
    eps = await episodes()
    assert names[6].read_bytes() == before[6], "episode 6: your file was replaced by the download"
    assert eps[6].anime_episode_state_code == "in_library" and eps[6].file_path == str(names[6])
    assert all(names[n].read_bytes() == before[n] for n in range(1, 6))
    assert sorted(p.name for p in names[6].parent.iterdir()) == sorted(names[n].name for n in range(1, 13))



async def _wait(check, seconds=40):
    for _ in range(int(seconds * 4)):
        if await check():
            return True
        await asyncio.sleep(0.25)
    return False


async def _episode_1():
    async with SessionLocal() as session:
        return await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))


async def _torrent():
    async with SessionLocal() as session:
        return await session.scalar(select(Torrent))


async def test_a_lost_downloads_share_keeps_the_episode_downloading_and_resumes_it(stack, tmp_path):
    share = tmp_path / "downloads"
    share.chmod(0)  # /downloads is away: nothing lists or writes there
    try:
        link_id, _ = await show(stack.url("/rss.xml"))
        await queue.defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
        await run_worker()
        assert await _wait(lambda: _waits_for_downloads())
        async with SessionLocal() as session:
            outage = await session.scalar(select(StorageOutage).where(StorageOutage.storage_code == "downloads"))
        assert (await _episode_1()).anime_episode_state_code == "downloading"
        assert outage is not None and outage.restored is False
    finally:
        share.chmod(0o755)  # it is back
    assert await storage.check_all() == ["downloads"]
    engine.session.apply_settings({"min_reconnect_time": 1})  # libtorrent calls a peer it just dropped again after 60 s
    async with SessionLocal() as session:
        assert await downloads.resume_waiting(session) == 1
    t = await _torrent()
    assert (t.torrent_state_code, t.error_reason_code) == ("downloading", None)

    async def checking():
        return (await _episode_1()).anime_episode_state_code == "checking"
    assert await _wait(checking), "the download did not go on once /downloads was back"


async def _waits_for_downloads():
    t = await _torrent()
    return t is not None and (t.torrent_state_code, t.error_reason_code) == ("error", "downloads_unreachable")


async def test_a_download_that_finished_just_before_a_restart_is_handed_on(stack):
    link_id, _ = await show(stack.url("/rss.xml"))
    await queue.defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
    await run_worker()

    async def finished():
        t = await _torrent()
        return t is not None and t.torrent_state_code == "seeding" and t.fastresume is not None
    assert await _wait(finished)
    await asyncio.to_thread(downloads.stop)
    async with SessionLocal() as session:  # the app stopped before it wrote the finish down
        t = await session.scalar(select(Torrent))
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        t.torrent_state_code, t.progress = "downloading", Decimal("0.9")
        ep.anime_episode_state_code = "downloading"
        await session.commit()
    await downloads.start(interface="127.0.0.1", dht=False, listen_port=0)

    async def handed_on():
        return (await _episode_1()).anime_episode_state_code == "checking" and (await _torrent()).torrent_state_code == "seeding"
    assert await _wait(handed_on, 20), "a finished download added back after a restart stayed Downloading"



def _import_job(db):
    return db.execute("SELECT id, status, attempts, scheduled_at FROM procrastinate_jobs WHERE task_name = 'import_episode' "
                      "ORDER BY id DESC LIMIT 1").fetchone()


async def test_an_import_waits_while_media_is_lost_and_runs_when_it_is_back(stack, db, tmp_path):
    media_dir = tmp_path / "media"
    try:
        ep, _ = await download_until_importing(stack, lambda: media_dir.chmod(0))  # /media goes away
        assert ep.anime_episode_state_code == "importing"
        job_id, status, attempts, scheduled_at = _import_job(db)
        assert status == "todo" and attempts == 1
        assert scheduled_at > queue.now() + timedelta(seconds=30)  # again in a minute, not given up
        assert queue.job_errors[job_id]["code"] == "storage_unreachable"
        async with SessionLocal() as session:
            outage = await session.scalar(select(StorageOutage).where(StorageOutage.storage_code == "media"))
        assert outage is not None and outage.restored is False
    finally:
        media_dir.chmod(0o755)  # it is back
    assert await queue.check_storage() == ["media"]
    assert _import_job(db)[3] <= queue.now()  # pulled to now
    await run_worker()
    ep = await _episode_1()
    assert ep.anime_episode_state_code == "in_library"
    t = await _torrent()
    download = Path(t.save_path) / library.pick_video(engine.files(t.id))[0]
    assert hashlib.sha256(Path(ep.file_path).read_bytes()).digest() == hashlib.sha256(download.read_bytes()).digest()
    async with SessionLocal() as session:
        assert (await session.scalar(select(StorageOutage))).restored is True


async def test_an_import_that_fails_5_times_marks_the_episode_failed_with_the_reason(stack, db, monkeypatch):
    def differs(source, dest):
        raise library.CopyMismatch(f"the copy in /media differs from the download: {dest.name}")

    monkeypatch.setattr(library, "copy_in", differs)
    ep, _ = await download_until_importing(stack)
    job_id, status, attempts, _ = _import_job(db)
    assert (status, attempts) == ("todo", 1)
    db.execute("UPDATE procrastinate_jobs SET attempts = 4, scheduled_at = now() WHERE id = %s", (job_id,))  # tries 2-4 failed too
    await run_worker()
    assert _import_job(db)[1] == "failed"
    async with SessionLocal() as session:
        ep = await session.get(AnimeEpisode, ep.id)
        m = await pipeline.media_of(session, ep.id)
    assert ep.anime_episode_state_code == "failed"
    assert m.error_reason_code == "copy_failed" and "differs from the download" in m.error_message


async def _in_library_episode(folder, tmp_path):
    path = f"{folder}/Season 01/Test Anime - S01E01 - The Beginning WEBDL-1080p.mp4"
    file = tmp_path / "media" / path.split("/media/", 1)[1]
    file.parent.mkdir(parents=True)
    file.write_bytes(b"x")
    async with SessionLocal() as session:
        ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        ep.anime_episode_state_code, ep.file_path = "in_library", path
        await session.commit()
        return ep.id


async def test_a_share_error_during_the_library_scan_marks_nothing_removed(stack, tmp_path, monkeypatch):
    link_id, folder = await show(stack.url("/rss.xml"))
    episode_id = await _in_library_episode(folder, tmp_path)
    monkeypatch.setattr(get_settings(), "library_dir", tmp_path / "media")

    def lost(path):
        raise OSError(errno.EHOSTDOWN, "Host is down", path)

    monkeypatch.setattr(library, "show_files", lost)
    assert await queue.reconcile_library() == 0
    async with SessionLocal() as session:
        assert (await session.get(AnimeEpisode, episode_id)).anime_episode_state_code == "in_library"
        outage = await session.scalar(select(StorageOutage).where(StorageOutage.storage_code == "media"))
    assert outage is not None and "errno 112" in outage.error_message


async def test_the_library_scan_leaves_the_app_answering(stack, tmp_path, monkeypatch):
    link_id, folder = await show(stack.url("/rss.xml"))
    await _in_library_episode(folder, tmp_path)
    original, ticks, during = library.show_files, 0, []

    def slow(path):
        before = ticks
        time.sleep(1)  # one folder on a slow share
        during.append(ticks - before)
        return original(path)

    monkeypatch.setattr(library, "show_files", slow)

    async def ticker():
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.05)

    running = asyncio.create_task(ticker())
    try:
        assert await queue.reconcile_library() == 0
    finally:
        running.cancel()
    assert during and during[0] >= 10  # a 1-second check on the event loop would allow 0



async def _by_number(n):
    async with SessionLocal() as session:
        return await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == n))


async def test_a_file_you_added_is_in_library_after_the_scan(stack):
    _, folder = await show(stack.url("/rss.xml"))
    path = Path(folder) / "Season 01" / "Test Anime - S01E01.mkv"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"mine")
    assert await queue.reconcile_library() == 0
    ep = await _by_number(1)
    assert (ep.anime_episode_state_code, ep.file_path, ep.file_size_bytes) == ("in_library", str(path), 4)


async def test_a_renamed_file_stays_in_library_under_its_new_name_and_keeps_its_release(stack, tmp_path):
    link_id, folder = await show(stack.url("/rss.xml"))
    episode_id = await _in_library_episode(folder, tmp_path)
    async with SessionLocal() as session:
        ep = await session.get(AnimeEpisode, episode_id)
        rel = AnimeSeasonRelease(anime_season_id=ep.anime_season_id, anime_episode_id=ep.id, release_source_code="rss", title=TITLE,
                                 info_hash="ab" * 20, magnet_uri="magnet:?xt=urn:btih:" + "ab" * 20, published_time=queue.now())
        session.add(rel)
        await session.flush()
        ep.anime_season_release_id, ep.file_size_bytes, release_id = rel.id, 1, rel.id
        await session.commit()
    old = Path((await _by_number(1)).file_path)
    new = old.rename(old.with_name("My own name - S01E01.mp4"))
    assert await queue.reconcile_library() == 0
    ep = await _by_number(1)
    assert (ep.anime_episode_state_code, ep.file_path, ep.anime_season_release_id) == ("in_library", str(new), release_id)
    async with SessionLocal() as session:
        assert await session.scalar(select(func.count()).select_from(AnimeEpisodeEvent)) == 0
    new.unlink()
    assert await queue.reconcile_library() == 1
    ep = await _by_number(1)
    assert (ep.anime_episode_state_code, ep.file_path, ep.file_size_bytes) == ("removed", None, None)
    async with SessionLocal() as session:
        assert await session.scalar(select(AnimeEpisodeEvent.description)) == str(new)


async def test_another_file_of_the_episode_takes_the_place_of_a_deleted_one(stack, tmp_path):
    _, folder = await show(stack.url("/rss.xml"))
    await _in_library_episode(folder, tmp_path)
    old = Path((await _by_number(1)).file_path)
    other = old.with_name("A better copy - S01E01.mkv")
    other.write_bytes(b"better")
    old.unlink()
    assert await queue.reconcile_library() == 0
    ep = await _by_number(1)
    assert (ep.anime_episode_state_code, ep.file_path, ep.file_size_bytes) == ("in_library", str(other), 6)


async def test_a_renamed_show_folder_is_followed_by_its_id(stack, tmp_path):
    _, folder = await show(stack.url("/rss.xml"))
    await _in_library_episode(folder, tmp_path)
    moved = Path(folder).rename(tmp_path / "media" / "測試 [tvdb-999001]")
    assert await queue.reconcile_library() == 0
    assert (await _by_number(1)).file_path.startswith(str(moved) + "/Season 01/")
    async with SessionLocal() as session:
        assert await session.scalar(select(Anime.library_folder)) == str(moved)


async def test_a_folder_no_show_has_is_counted_and_never_added(stack, tmp_path, monkeypatch):
    from app.services import folders

    sent = []
    monkeypatch.setattr(folders, "waiting", 0)
    monkeypatch.setattr(folders.hub, "publish", lambda kind, data: sent.append((kind, data)))
    await show(stack.url("/rss.xml"))
    path = tmp_path / "media" / "Orb (2024) [tvdb-421583]" / "Season 01" / "Orb - S01E01.mkv"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"x")
    for _ in range(2):
        await queue.reconcile_library()
    assert folders.waiting == 1 and sent == [("folders.updated", {"count": 1})]  # said once, when it changes
    async with SessionLocal() as session:
        assert await session.scalar(select(func.count()).select_from(Anime)) == 1


async def test_the_scan_changes_no_file(stack, tmp_path):
    _, folder = await show(stack.url("/rss.xml"))
    await _in_library_episode(folder, tmp_path)
    for name in ("Season 01/[ANi] 測試動畫 - 02 [1080P].mp4", "Season 01/Test Anime - S01E01.ass", "folder.jpg"):
        (Path(folder) / name).write_bytes(b"abc")
    seen = lambda: sorted((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in (tmp_path / "media").rglob("*"))
    before = seen()
    await queue.reconcile_library()
    assert seen() == before and (await _by_number(2)).anime_episode_state_code == "in_library"


async def _in_library_then_damaged(stack, db, flip=True):
    """Episode 1 in the library, then one byte of its download changed, the way a share can store it wrong."""
    ep, _ = await download_until_importing(stack)
    await run_worker()
    t = await _torrent()
    download = Path(t.save_path) / library.pick_video(engine.files(t.id))[0]
    if flip:
        data = bytearray(download.read_bytes())
        data[len(data) // 2] ^= 0xFF
        download.write_bytes(bytes(data))
    return ep.id, download


async def _download_again(episode_id):
    async with SessionLocal() as session:
        await downloads.start_download(session, await session.get(AnimeEpisode, episode_id))


async def test_a_damaged_download_is_fetched_again_and_imported(stack, db, tmp_path, caplog):
    episode_id, download = await _in_library_then_damaged(stack, db)
    engine.session.apply_settings({"min_reconnect_time": 1})  # libtorrent calls a peer it just dropped again after 60 s
    await _download_again(episode_id)
    await run_worker()
    assert "differ from the torrent, downloading them again" in caplog.text
    assert (await _episode_1()).anime_episode_state_code in ("downloading", "checking")

    async def in_library():
        await run_worker()
        return (await _episode_1()).anime_episode_state_code == "in_library"
    assert await _wait(in_library), (await _episode_1()).anime_episode_state_code
    seed = next((tmp_path / "seed").iterdir())
    ep = await _episode_1()
    assert hashlib.sha256(Path(ep.file_path).read_bytes()).digest() == hashlib.sha256(seed.read_bytes()).digest()
    async with SessionLocal() as session:
        assert (await pipeline.media_of(session, episode_id)).error_reason_code is None


async def test_a_download_damaged_twice_stays_failed_with_the_reason(stack, db):
    episode_id, download = await _in_library_then_damaged(stack, db)
    async with SessionLocal() as session:  # the pieces were already downloaded once again
        m = await pipeline.media_of(session, episode_id)
        m.error_reason_code, m.error_message = "download_damaged", "1 piece(s) differ from the torrent"
        await session.commit()
    await _download_again(episode_id)
    await run_worker()
    async with SessionLocal() as session:
        ep = await session.get(AnimeEpisode, episode_id)
        m = await pipeline.media_of(session, episode_id)
    assert ep.anime_episode_state_code == "failed"
    assert m.error_reason_code == "download_damaged" and "differ from the torrent" in m.error_message
    assert (await _torrent()).torrent_state_code == "seeding"  # no recheck: it never loops


async def test_a_lost_downloads_share_during_the_check_waits_instead_of_failing(stack, db, tmp_path):
    episode_id, download = await _in_library_then_damaged(stack, db, flip=False)
    share = tmp_path / "downloads"
    share.chmod(0)
    try:
        await _download_again(episode_id)
        await run_worker()
        job_id, status, attempts, scheduled_at = db.execute(
            "SELECT id, status, attempts, scheduled_at FROM procrastinate_jobs WHERE task_name = 'check_media' "
            "ORDER BY id DESC LIMIT 1").fetchone()
        assert (status, attempts) == ("todo", 1) and scheduled_at > queue.now() + timedelta(seconds=30)
        assert queue.job_errors[job_id]["code"] == "storage_unreachable"
        assert (await _episode_1()).anime_episode_state_code == "checking"
    finally:
        share.chmod(0o755)
    assert await queue.check_storage() == ["downloads"]
    await run_worker()
    await run_worker()
    assert (await _episode_1()).anime_episode_state_code == "in_library"



async def test_a_seeding_torrent_comes_back_from_a_lost_downloads_share_as_seeding(stack):
    link_id, _ = await show(stack.url("/rss.xml"))
    async with SessionLocal() as session:
        link = await session.get(AnimeSeasonLink, link_id)
        release = AnimeSeasonRelease(anime_season_id=link.anime_season_id, release_source_code="rss", title=TITLE,
                                     info_hash="b" * 40, published_time=datetime.now(UTC))
        session.add(release)
        await session.flush()
        session.add(Torrent(anime_season_release_id=release.id, torrent_state_code="error", progress=Decimal("1"),
                            error_reason_code="downloads_unreachable", save_path=str(get_settings().downloads_dir)))
        await session.commit()
    async with SessionLocal() as session:
        assert await downloads.resume_waiting(session) == 1
    t = await _torrent()
    assert (t.torrent_state_code, t.error_reason_code) == ("seeding", None)  # tick_seeding still ends its seeding


async def test_waiting_for_a_lost_share_uses_none_of_the_five_tries(stack, db, tmp_path):
    media_dir = tmp_path / "media"
    try:
        await download_until_importing(stack, lambda: media_dir.chmod(0))
        job_id, _, attempts, _ = _import_job(db)
        assert attempts == 1
        for _ in range(3):  # three more minutes with /media away
            db.execute("UPDATE procrastinate_jobs SET scheduled_at = now() WHERE id = %s", (job_id,))
            await run_worker()
        assert _import_job(db)[2] == 1, "each wait for /media took one of the 5 tries"
    finally:
        media_dir.chmod(0o755)
