"""The shares /media and /downloads: what counts as lost, and the storage_outage row each loss keeps."""
import asyncio
import errno
import os
import time

import pytest

from app.config import get_settings
from app.services import storage


@pytest.fixture
def shares(tmp_path, monkeypatch):
    s = get_settings()
    for name, attr in (("media", "library_dir"), ("downloads", "downloads_dir")):
        (tmp_path / name).mkdir()
        monkeypatch.setattr(s, attr, tmp_path / name)
    yield tmp_path
    for name in ("media", "downloads"):
        os.chmod(tmp_path / name, 0o755)


def test_a_share_error_number_reads_as_a_lost_share_and_file_not_found_does_not():
    lost = OSError(errno.EHOSTDOWN, "Host is down")
    assert storage.is_share_error(lost)
    assert storage.describe(lost) == "Host is down (errno 112)"
    assert not storage.is_share_error(FileNotFoundError(errno.ENOENT, "No such file or directory"))
    assert not storage.is_share_error(ValueError("not an OSError"))


async def test_a_hung_share_reads_as_away_after_the_time_limit(shares, monkeypatch):
    monkeypatch.setattr(storage, "PROBE_SECONDS", 0.2)
    monkeypatch.setattr(storage, "_check", lambda code, expect_files: time.sleep(1))
    started = time.monotonic()
    assert await storage.probe("media") == "no answer in 0.2 s"
    assert time.monotonic() - started < 0.8


async def test_a_share_that_answers_has_no_reason(shares):
    assert await storage.probe("media") is None
    assert await storage.probe("downloads") is None
    assert await storage.probe("media", expect_files=True) == "empty while the database lists files"


async def test_two_reports_at_once_open_one_outage(shares, db):
    await asyncio.gather(storage.report("media", "Host is down (errno 112)"),
                         storage.report("media", "Host is down (errno 112)"))
    assert db.execute("SELECT storage_code, error_message, restored FROM storage_outage").fetchall() == [
        ("media", "Host is down (errno 112)", False)]


async def test_the_outage_is_restored_when_the_share_answers_again(shares, db):
    os.chmod(shares / "media", 0)
    assert await storage.check_all() == []
    assert db.execute("SELECT storage_code, error_message, restored FROM storage_outage").fetchall() == [
        ("media", "Permission denied (errno 13)", False)]
    assert await storage.check_all() == []  # still away: still one row
    os.chmod(shares / "media", 0o755)
    assert await storage.check_all() == ["media"]
    assert db.execute("SELECT restored, updated_time > created_time FROM storage_outage").fetchall() == [(True, True)]



async def test_a_share_that_hangs_holds_one_thread_however_many_ask(shares, monkeypatch):
    calls = []

    def hung(code, expect_files):
        calls.append(code)
        time.sleep(0.5)
        return None

    monkeypatch.setattr(storage, "_check", hung)
    monkeypatch.setattr(storage, "PROBE_SECONDS", 0.1)
    monkeypatch.setattr(storage, "_asking", {})  # no check left running by an earlier test
    answers = await asyncio.gather(*(storage.probe("media") for _ in range(5)))
    assert answers == ["no answer in 0.1 s"] * 5
    assert calls == ["media"]  # one thread waits on the share, not one per request
    await asyncio.sleep(0.6)
