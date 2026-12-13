"""Log files: one per day under <data>/log/<yyyy-mm-dd>.log (the day in TZ), kept LOG_RETENTION_DAYS days,
the same lines on stdout for `docker logs`. Key values from the settings never reach a line: they print as ***."""
import logging
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

FORMAT = "%(asctime)s %(levelname)-7s %(area)-10s %(message)s"
# Libraries that would bury the app's own lines at DEBUG.
QUIET = ("httpx", "httpcore", "sqlalchemy", "procrastinate", "asyncio", "alembic", "PIL", "multipart", "watchfiles")
_installed: list[tuple[logging.Logger, logging.Handler]] = []


class LineFormatter(logging.Formatter):
    """`2026-12-01 21:04:13.512 INFO    convert    message`, with every key value replaced by ***."""

    def __init__(self, tz: ZoneInfo, keys: list[str]):
        super().__init__(FORMAT)
        self.tz = tz
        self.keys = sorted({k for k in keys if k and len(k) >= 4}, key=len, reverse=True)

    def formatTime(self, record, datefmt=None):
        t = datetime.fromtimestamp(record.created, self.tz)
        return t.strftime("%Y-%m-%d %H:%M:%S") + f".{int(record.msecs):03d}"

    def format(self, record):
        record.area = record.name.rsplit(".", 1)[-1]
        text = super().format(record)
        for key in self.keys:
            text = text.replace(key, "***")
        return text


class DailyFileHandler(logging.Handler):
    """Writes to <folder>/<day>.log; on the first line of a new day it opens that day's file and deletes the
    dated .log files older than `retention_days` (on 2026-12-31 that is 2026-11-30.log)."""

    def __init__(self, folder: Path, retention_days: int, clock: Callable[[], datetime]):
        super().__init__()
        self.folder, self.retention_days, self.clock = Path(folder), retention_days, clock
        self.day: date | None = None
        self.stream = None

    def emit(self, record):
        try:
            day = self.clock().date()
            if day != self.day:
                self._open(day)
            self.stream.write(self.format(record) + "\n")
            self.stream.flush()
        except Exception:
            self.handleError(record)

    def _open(self, day: date) -> None:
        if self.stream:
            self.stream.close()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.stream = open(self.folder / f"{day.isoformat()}.log", "a", encoding="utf-8")
        self.day = day
        self._prune(day)

    def _prune(self, today: date) -> None:
        for f in self.folder.glob("*.log"):
            try:
                age = (today - date.fromisoformat(f.stem)).days
            except ValueError:
                continue  # not one of ours
            if age > self.retention_days:
                f.unlink(missing_ok=True)

    def close(self):
        if self.stream:
            self.stream.close()
            self.stream = None
        super().close()


def _keys(settings) -> list[str]:
    return [settings.tmdb_api_key, settings.tvdb_api_key, settings.tvdb_pin, settings.llm_api_key,
            settings.jellyfin_api_key, settings.migrate_sonarr_api_key, settings.oidc_client_secret]


def setup(settings) -> None:
    """Called first in the app's lifespan. Running it again replaces the handlers it added before."""
    teardown()
    tz = ZoneInfo(settings.tz)
    level = getattr(logging, settings.log_level.upper(), logging.DEBUG)
    formatter = LineFormatter(tz, _keys(settings))
    to_file = DailyFileHandler(Path(settings.data_dir) / "log", settings.log_retention_days, clock=lambda: datetime.now(tz))
    to_stdout = logging.StreamHandler(sys.stdout)
    root = logging.getLogger()
    for h in (to_file, to_stdout):
        h.setFormatter(formatter)
        root.addHandler(h)
        _installed.append((root, h))
    root.setLevel(level)
    for name in QUIET:
        logging.getLogger(name).setLevel(logging.WARNING)
    # uvicorn keeps its own handlers; its lines go to the file too. One line per API call only at DEBUG.
    for name in ("uvicorn", "uvicorn.access"):
        logging.getLogger(name).addHandler(to_file)
        _installed.append((logging.getLogger(name), to_file))
    logging.getLogger("uvicorn.access").setLevel(logging.INFO if level <= logging.DEBUG else logging.WARNING)
    logging.getLogger(__name__).info("logging at %s to %s", logging.getLevelName(level), to_file.folder)


def teardown() -> None:
    while _installed:
        logger, handler = _installed.pop()
        logger.removeHandler(handler)
        if handler not in (h for _, h in _installed):
            handler.close()
