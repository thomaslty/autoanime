import threading
import time

import pytest

from app.services.engine import AddRequest, Engine
from tests.torrent_helpers import Seeder, make_torrent


def wait_for(check, seconds=40):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if check():
            return True
        time.sleep(0.2)
    return False


@pytest.fixture
def seeded(tmp_path):
    torrent, info_hash = make_torrent(tmp_path / "seed", "[ANi] Test Show - 01 [1080P][Baha][WEB-DL].mp4")
    seeder = Seeder(torrent, tmp_path / "seed")
    yield torrent, info_hash, seeder
    seeder.close()


def start_engine():
    e = Engine()
    e.start(listen_port=0, interface="127.0.0.1", dht=False)
    return e


def test_magnet_downloads_to_seeding_with_pwrite(seeded, tmp_path):
    torrent, info_hash, seeder = seeded
    e = start_engine()
    finished, resume = threading.Event(), {}
    e.on_finished = lambda tid: finished.set()
    e.on_resume_data = lambda tid, data: resume.__setitem__(tid, data)
    try:
        assert e.session.get_settings()["disk_write_mode"] == 0
        added = e.add(AddRequest(torrent_id=7, save_path=str(tmp_path / "downloads"),
                                 magnet=seeder.magnet(info_hash, "test")))
        assert added == info_hash
        assert finished.wait(40), "download did not finish"
        assert wait_for(lambda: e.status(7) and e.status(7).state == "seeding")
        path, size = e.files(7)[0]
        assert (tmp_path / "downloads" / path).read_bytes() == (tmp_path / "seed" / path).read_bytes()
        assert wait_for(lambda: 7 in resume)
    finally:
        e.stop()


def test_restart_resumes_from_fastresume_without_downloading_again(seeded, tmp_path):
    torrent, info_hash, seeder = seeded
    e = start_engine()
    finished, resume = threading.Event(), {}
    e.on_finished = lambda tid: finished.set()
    e.on_resume_data = lambda tid, data: resume.__setitem__(tid, data)
    e.add(AddRequest(torrent_id=8, save_path=str(tmp_path / "downloads"), torrent_file=torrent))
    e.session.find_torrent  # session is live
    e._handles[8].connect_peer(("127.0.0.1", seeder.port))
    assert finished.wait(40)
    e.stop()
    assert 8 in resume
    seeder.close()

    again = start_engine()
    try:
        again.add(AddRequest(torrent_id=8, save_path=str(tmp_path / "downloads"), fastresume=resume[8]))
        assert wait_for(lambda: again.status(8) and again.status(8).state == "seeding", 20)
        assert again.status(8).progress == 1.0
    finally:
        again.stop()


def test_remove_with_delete_files_deletes_the_download_copy(seeded, tmp_path):
    torrent, info_hash, seeder = seeded
    e = start_engine()
    finished = threading.Event()
    e.on_finished = lambda tid: finished.set()
    try:
        e.add(AddRequest(torrent_id=9, save_path=str(tmp_path / "downloads"), magnet=seeder.magnet(info_hash, "x")))
        assert finished.wait(40)
        path, _ = e.files(9)[0]
        e.remove(9, delete_files=True)
        assert wait_for(lambda: not (tmp_path / "downloads" / path).exists(), 10)
    finally:
        e.stop()
