"""Jellyfin: the library list, the test call and the one-library reload, with the key only ever in a header."""
import socket

import pytest

from app import queue
from app.config import get_settings
from app.services import jellyfin
from tests.jellyfin_server import ANIME, KEY, MOVIES, JellyfinServer


@pytest.fixture
def jf(monkeypatch):
    server = JellyfinServer()
    monkeypatch.setattr(get_settings(), "jellyfin_url", server.url)
    monkeypatch.setattr(get_settings(), "jellyfin_api_key", KEY)
    yield server
    server.close()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_the_key_goes_in_the_header_never_the_address(jf):
    await jellyfin.refresh_library(ANIME)
    [(method, path, header)] = jf.calls
    assert method == "POST" and path.split("?")[0] == f"/Items/{ANIME}/Refresh" and header == f'MediaBrowser Token="{KEY}"'
    assert KEY not in path


async def test_the_reload_asks_jellyfin_to_read_new_files(jf):
    """With no mode Jellyfin 10.11 adds a new file and reads nothing about it: the episode lands under Season Unknown."""
    await jellyfin.refresh_library(ANIME)
    assert jf.calls[0][1] == f"/Items/{ANIME}/Refresh?metadataRefreshMode=Default&imageRefreshMode=Default"


async def test_server_info_gives_the_name_and_version(jf):
    assert await jellyfin.server_info() == {"serverName": "autoanime-test", "version": "10.11.8"}


async def test_libraries_give_name_id_and_refresh_status(jf):
    jf.status[ANIME] = "Active"
    assert await jellyfin.libraries() == [
        {"id": ANIME, "name": "Anime", "collectionType": "tvshows", "refreshStatus": "Active"},
        {"id": MOVIES, "name": "Movies", "collectionType": "movies", "refreshStatus": "Idle"}]


async def test_a_refused_key_is_key_rejected(jf, monkeypatch):
    monkeypatch.setattr(get_settings(), "jellyfin_api_key", "wrong")
    with pytest.raises(jellyfin.JellyfinKeyRejected) as e:
        await jellyfin.libraries()
    assert e.value.code == "jellyfin_key_rejected" and e.value.status == 401
    assert "wrong" not in str(e.value) and jf.url not in str(e.value)


async def test_a_library_jellyfin_no_longer_has_is_library_missing(jf):
    with pytest.raises(jellyfin.JellyfinLibraryMissing) as e:
        await jellyfin.refresh_library("0" * 32)
    assert e.value.code == "jellyfin_library_missing" and e.value.status == 404


async def test_no_answer_is_unreachable(jf, monkeypatch):
    jf.answer = 503
    with pytest.raises(jellyfin.JellyfinUnreachable) as e:
        await jellyfin.refresh_library(ANIME)
    assert e.value.code == "jellyfin_unreachable" and e.value.status == 503
    monkeypatch.setattr(get_settings(), "jellyfin_url", f"http://127.0.0.1:{free_port()}")
    with pytest.raises(jellyfin.JellyfinUnreachable) as e:
        await jellyfin.server_info()
    assert e.value.status is None


def test_jellyfin_counts_as_set_only_with_both_address_and_key(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "jellyfin_url", "http://jellyfin:8096")
    monkeypatch.setattr(s, "jellyfin_api_key", "")
    assert not s.jellyfin_configured
    monkeypatch.setattr(s, "jellyfin_api_key", KEY)
    assert s.jellyfin_configured and s.jellyfin_reload_gap_seconds == 30


# --- the reload job: at once, then one more when Jellyfin is idle and the gap has passed ---------------------------

@pytest.fixture
async def reloads(jf, monkeypatch, db):
    """Jellyfin set, Anime picked, no reload sent yet, the queue open."""
    db.execute(f"UPDATE app_setting SET jellyfin_library_id = '{ANIME}'")
    monkeypatch.setattr(queue, "last_jellyfin_reload", None)
    async with queue.proc_app.open_async():
        yield jf


async def run_worker():
    await queue.proc_app.run_worker_async(queues=queue.QUEUES, wait=False, install_signal_handlers=False, listen_notify=False)


async def waiting_jobs() -> list:
    return list(await queue.proc_app.job_manager.list_jobs_async(task="reload_jellyfin", status="todo"))


def time_passes(db, seconds: int):
    """The gap is measured from the last reload: move it back, and let the job that waits run now."""
    queue.last_jellyfin_reload -= seconds
    db.execute("UPDATE procrastinate_jobs SET scheduled_at = now() WHERE task_name = 'reload_jellyfin' AND status = 'todo'")


async def test_the_first_import_reloads_at_once(reloads):
    await queue.reload_jellyfin_soon()
    await run_worker()
    assert reloads.refreshes(ANIME) == 1 and reloads.refreshes(MOVIES) == 0


async def test_a_burst_of_100_imports_makes_at_most_2_reloads_a_minute(reloads, db):
    for _ in range(100):
        await queue.reload_jellyfin_soon()
    assert len(await waiting_jobs()) == 1
    await run_worker()
    assert reloads.refreshes() == 1
    for _ in range(100):
        await queue.reload_jellyfin_soon()
    await run_worker()
    waiting = await waiting_jobs()
    assert reloads.refreshes() == 1 and len(waiting) == 1
    assert 25 <= (waiting[0].scheduled_at - queue.now()).total_seconds() <= 31
    for _ in range(100):
        await queue.reload_jellyfin_soon()
    assert len(await waiting_jobs()) == 1
    time_passes(db, 31)
    await run_worker()
    assert reloads.refreshes() == 2 and await waiting_jobs() == []


async def test_imports_during_a_scan_make_one_more_reload_once_jellyfin_is_idle(reloads, db):
    await queue.reload_jellyfin_soon()
    await run_worker()
    reloads.status[ANIME] = "Active"
    for _ in range(3):
        await queue.reload_jellyfin_soon()
    time_passes(db, 31)
    await run_worker()
    waiting = await waiting_jobs()
    assert reloads.refreshes() == 1 and len(waiting) == 1
    assert 5 <= (waiting[0].scheduled_at - queue.now()).total_seconds() <= 11
    reloads.status[ANIME] = "Idle"
    time_passes(db, 0)
    await run_worker()
    assert reloads.refreshes() == 2


async def test_nothing_is_queued_without_a_library_or_without_jellyfin(reloads, db, monkeypatch):
    db.execute("UPDATE app_setting SET jellyfin_library_id = NULL")
    await queue.reload_jellyfin_soon()
    db.execute(f"UPDATE app_setting SET jellyfin_library_id = '{ANIME}'")
    monkeypatch.setattr(get_settings(), "jellyfin_url", "")
    await queue.reload_jellyfin_soon()
    assert list(await queue.proc_app.job_manager.list_jobs_async(task="reload_jellyfin")) == []


async def test_a_refused_key_fails_the_reload_at_once(reloads, monkeypatch):
    monkeypatch.setattr(get_settings(), "jellyfin_api_key", "wrong")
    await queue.reload_jellyfin_soon()
    await run_worker()
    job = list(await queue.proc_app.job_manager.list_jobs_async(task="reload_jellyfin"))[0]
    assert job.status == "failed" and job.attempts == 1
    assert queue.job_errors[job.id] == {"code": "jellyfin_key_rejected", "detail": {"status": 401}}


async def test_a_library_jellyfin_no_longer_has_fails_the_reload_at_once(reloads, db):
    db.execute(f"UPDATE app_setting SET jellyfin_library_id = '{'0' * 32}'")
    await queue.reload_jellyfin_soon()
    await run_worker()
    job = list(await queue.proc_app.job_manager.list_jobs_async(task="reload_jellyfin"))[0]
    assert job.status == "failed" and queue.job_errors[job.id]["code"] == "jellyfin_library_missing"


async def test_jellyfin_down_is_retried_and_the_log_never_has_the_key(reloads, caplog):
    reloads.answer = 503
    await queue.reload_jellyfin_soon()
    await run_worker()
    job = list(await queue.proc_app.job_manager.list_jobs_async(task="reload_jellyfin"))[0]
    assert job.status == "todo" and job.attempts == 1 and job.scheduled_at > queue.now()
    assert queue.job_errors[job.id] == {"code": "jellyfin_unreachable", "detail": {"status": 503}}
    assert "jellyfin_unreachable" in caplog.text and KEY not in caplog.text
