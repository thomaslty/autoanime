import asyncio
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, select

from app import queue
from app.config import get_settings
from app.db import SessionLocal
from app.models import AnimeEpisode, AnimeSeasonLink, AnimeSeasonRelease, Torrent
from app.services import catalog, downloads
from app.services.engine import engine
from app.services.tvdb import TvdbEpisode
from tests.feed_server import FeedServer, rss
from tests.torrent_helpers import Seeder, make_torrent

TITLE = "[ANi]  測試動畫 - 01 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]"


@pytest.fixture
async def stack(tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "library_dir", tmp_path / "media")
    monkeypatch.setattr(s, "downloads_dir", tmp_path / "downloads")
    (tmp_path / "media").mkdir()
    torrent, info_hash = make_torrent(tmp_path / "seed", TITLE.strip() + ".mp4")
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
