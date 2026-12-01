import asyncio
import time
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, select

from app import queue
from app.config import get_settings
from app.db import SessionLocal
from app.models import AnimeEpisode, AnimeSeason, AnimeSeasonLink, AnimeSeasonRelease, Torrent
from app.services import catalog, downloads, library
from app.services.engine import engine
from app.services.tvdb import TvdbEpisode
from tests.feed_server import FeedServer, rss
from tests.jellyfin_server import ANIME, KEY, JellyfinServer
from tests.media_helpers import make_video
from tests.torrent_helpers import Seeder, make_torrent

TITLE = "[ANi]  測試動畫 - 01 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]"


@pytest.fixture
async def stack(tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "library_dir", tmp_path / "media")
    monkeypatch.setattr(s, "downloads_dir", tmp_path / "downloads")
    (tmp_path / "media").mkdir()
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
    monkeypatch.setattr(engine, "stop", lambda: downloads.on_resume_data(torrent_id, b"saved at shutdown"))
    await asyncio.to_thread(downloads.stop)
    # Then the app's event loop closes, which cancels any save still running.
    for task in asyncio.all_tasks():
        if task.get_coro().__name__ == "_save_resume":
            task.cancel()
    async with SessionLocal() as session:
        assert (await session.get(Torrent, torrent_id)).fastresume == b"saved at shutdown"


async def download_until_importing(stack):
    link_id, folder = await show(stack.url("/rss.xml"))
    await queue.defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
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
    async with SessionLocal() as session:
        ep2 = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 2))
        ep2.anime_episode_state_code, ep2.file_path = "in_library", f"{folder}/Season 01/ep2.mp4"
        await session.commit()
    await queue.defer("fetch_feed", lock=f"fetch-{link_id}", link_id=link_id)
    for _ in range(200):
        await run_worker()
        async with SessionLocal() as session:
            ep = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.episode_number == 1))
        if ep.anime_episode_state_code not in ("wanted", "queued", "downloading", "checking"):
            break
        await asyncio.sleep(0.25)
    assert ep.anime_episode_state_code == "importing"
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
