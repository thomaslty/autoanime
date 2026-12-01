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


@pytest.fixture
def folder(tmp_path):
    import os
    root = tmp_path / "seed" / "Pack"
    root.mkdir(parents=True)
    for name in ("01.mkv", "02.mkv", "Subs.zip"):
        (root / name).write_bytes(os.urandom(1024 * 1024 if name.endswith(".mkv") else 100 * 1024))
    from tests.torrent_helpers import make_folder_torrent
    torrent, info_hash = make_folder_torrent(root)
    seeder = Seeder(torrent, tmp_path / "seed")
    yield torrent, info_hash, seeder, root
    seeder.close()


def test_only_the_files_with_a_priority_are_written_and_each_one_reports_when_done(folder, tmp_path):
    torrent, info_hash, seeder, root = folder
    e = start_engine()
    done = []
    e.on_file_finished = lambda tid, index: done.append(index)
    try:
        # as after a collection is read: nothing wanted yet, then Start picks two of the three files
        e.add(AddRequest(torrent_id=9, save_path=str(tmp_path / "dl"), torrent_file=torrent, file_priorities=[0, 0, 0]))
        index = {p: i for i, p, _ in e.file_list(9)}
        assert sorted(index) == ["Pack/01.mkv", "Pack/02.mkv", "Pack/Subs.zip"]
        priorities = [0, 0, 0]
        priorities[index["Pack/01.mkv"]] = priorities[index["Pack/Subs.zip"]] = 4
        e.set_file_priorities(9, priorities)
        e._handles[9].connect_peer(("127.0.0.1", seeder.port))
        assert wait_for(lambda: sorted(done) == sorted([index["Pack/01.mkv"], index["Pack/Subs.zip"]]))
        assert (tmp_path / "dl" / "Pack/01.mkv").read_bytes() == (root / "01.mkv").read_bytes()
        assert not (tmp_path / "dl" / "Pack/02.mkv").exists() or (tmp_path / "dl" / "Pack/02.mkv").stat().st_blocks == 0
    finally:
        e.stop()


def test_a_magnet_being_read_fetches_only_the_start_and_the_middle_of_each_episode_into_the_file_itself(folder, tmp_path):
    torrent, info_hash, seeder, root = folder
    e = start_engine()
    MB, KB = 1024 * 1024, 1024

    def parts(files):
        return ({i: [(0, 128 * KB), (MB // 2 - 64 * KB, MB // 2 + 64 * KB)] for i, p, _ in files if p.endswith(".mkv")},
                [i for i, p, _ in files if p.endswith(".zip")])

    try:
        e.add(AddRequest(torrent_id=10, save_path=str(tmp_path / "dl"), magnet=seeder.magnet(info_hash, "pack"), parts_of=parts))
        assert wait_for(lambda: e.has_metadata(10))
        p, w = parts(e.file_list(10))
        pieces = e.fetch_parts(10, p, w)
        assert wait_for(lambda: e.have_pieces(10, pieces))
        for name in ("01.mkv", "02.mkv"):
            got, real = (tmp_path / "dl" / "Pack" / name).read_bytes(), (root / name).read_bytes()
            assert got[:128 * KB] == real[:128 * KB]
            assert got[MB // 2 - 64 * KB:MB // 2 + 64 * KB] == real[MB // 2 - 64 * KB:MB // 2 + 64 * KB]
            between = got[256 * KB:MB // 2 - 128 * KB]
            assert between == b"\0" * len(between)   # the part between never came
        assert (tmp_path / "dl" / "Pack/Subs.zip").read_bytes() == (root / "Subs.zip").read_bytes()
    finally:
        e.stop()
