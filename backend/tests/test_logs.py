import logging
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app import logs

TZ = ZoneInfo("America/Toronto")


class Clock:
    def __init__(self, when: datetime):
        self.when = when

    def __call__(self) -> datetime:
        return self.when


def logger_with(handler: logging.Handler, name: str) -> logging.Logger:
    log = logging.getLogger(f"test.{name}")
    log.handlers[:] = [handler]
    log.propagate = False
    log.setLevel(logging.DEBUG)
    return log


def test_lines_go_to_a_file_named_for_the_day(tmp_path: Path):
    clock = Clock(datetime(2026, 12, 1, 23, 59, tzinfo=TZ))
    h = logs.DailyFileHandler(tmp_path, retention_days=30, clock=clock)
    h.setFormatter(logs.LineFormatter(TZ, keys=[]))
    logger_with(h, "day").info("added torrent 3f2a9c1e")
    h.close()
    text = (tmp_path / "2026-12-01.log").read_text()
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} INFO    day        added torrent 3f2a9c1e\n", text)


def test_after_midnight_a_new_file_starts(tmp_path: Path):
    clock = Clock(datetime(2026, 12, 1, 23, 59, 59, tzinfo=TZ))
    h = logs.DailyFileHandler(tmp_path, retention_days=30, clock=clock)
    log = logger_with(h, "midnight")
    log.info("before")
    clock.when = datetime(2026, 12, 2, 0, 0, 1, tzinfo=TZ)
    log.info("after")
    h.close()
    assert "before" in (tmp_path / "2026-12-01.log").read_text()
    assert (tmp_path / "2026-12-02.log").read_text().strip().endswith("after")


def test_a_31_day_old_file_is_deleted_and_a_30_day_old_one_kept(tmp_path: Path):
    for name in ("2026-10-31.log", "2026-11-01.log", "notes.txt"):
        (tmp_path / name).write_text("old\n")
    h = logs.DailyFileHandler(tmp_path, retention_days=30, clock=Clock(datetime(2026, 12, 1, 8, 0, tzinfo=TZ)))
    logger_with(h, "prune").info("first line of the day")
    h.close()
    assert not (tmp_path / "2026-10-31.log").exists()
    assert (tmp_path / "2026-11-01.log").exists()
    assert (tmp_path / "notes.txt").exists()


def test_a_key_value_is_never_written(tmp_path: Path):
    h = logs.DailyFileHandler(tmp_path, retention_days=30, clock=Clock(datetime(2026, 12, 1, 8, 0, tzinfo=TZ)))
    h.setFormatter(logs.LineFormatter(TZ, keys=["sk-abc123secret", ""]))
    log = logger_with(h, "keys")
    log.warning("GET https://api.themoviedb.org/3/tv/1?api_key=sk-abc123secret answered 401")
    try:
        raise RuntimeError("url had api_key=sk-abc123secret")
    except RuntimeError:
        log.exception("failed")
    h.close()
    text = (tmp_path / "2026-12-01.log").read_text()
    assert "sk-abc123secret" not in text
    assert "api_key=***" in text


def test_info_level_writes_no_debug_line(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    from app.config import Settings
    s = Settings(data_dir=tmp_path)
    logs.setup(s)
    try:
        logging.getLogger("app.services.convert").debug("the ffmpeg command")
        logging.getLogger("app.services.convert").info("ep 29 done in 2 m 10 s")
    finally:
        logs.teardown()
    text = next((tmp_path / "log").glob("*.log")).read_text()
    assert "ep 29 done" in text and "the ffmpeg command" not in text


def test_the_level_is_debug_unless_set(monkeypatch):
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    from app.config import Settings
    s = Settings(_env_file=None)
    assert s.log_level == "DEBUG" and s.log_retention_days == 30
