import json
import logging
import re
import socket
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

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



# --- error answers, outside calls ------------------------------------------------------------------------------------


def closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Site:
    """A real HTTP server on 127.0.0.1: answers 200 with a JSON body, or the status set for a path."""

    def __init__(self):
        self.status: dict[str, int] = {}
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path = self.path.split("?", 1)[0]
                code = site.status.get(path, 200)
                body = json.dumps({"ok": True} if code == 200 else {"error": "down"}).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.httpd.server_port}{path}"

    def close(self):
        self.httpd.shutdown()


async def app_client():
    from app.main import create_app
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test")


async def test_an_error_answer_is_in_the_log_with_its_reason(monkeypatch, caplog):
    from app.config import get_settings
    from app.services import tmdb
    monkeypatch.setattr(tmdb, "BASE", f"http://127.0.0.1:{closed_port()}/3")  # TMDB does not answer
    monkeypatch.setattr(get_settings(), "tmdb_api_key", "SECRETVALUE")
    caplog.set_level(logging.DEBUG)
    async with await app_client() as api:
        r = await api.get("/api/tmdb/search", params={"q": "frieren"})
    assert r.status_code == 502
    lines = [rec for rec in caplog.records if rec.name == "app.api"]
    assert len(lines) == 1 and lines[0].levelno == logging.WARNING
    assert "GET /api/tmdb/search → 502 tmdb_unreachable" in lines[0].getMessage() and "TmdbError" in lines[0].getMessage()
    assert "SECRETVALUE" not in caplog.text


async def test_a_refused_request_is_an_info_line(caplog):
    caplog.set_level(logging.DEBUG)
    async with await app_client() as api:
        r = await api.get("/api/anime/999999")
    assert r.status_code == 404
    lines = [rec for rec in caplog.records if rec.name == "app.api"]
    assert len(lines) == 1 and lines[0].levelno == logging.INFO and "404 not_found" in lines[0].getMessage()


async def test_every_outside_call_is_logged_without_its_query(caplog):
    from app.services import http
    site = Site()
    caplog.set_level(logging.DEBUG)
    try:
        async with httpx.AsyncClient(transport=http.LoggingTransport()) as c:
            assert (await c.get(site.url("/v0/calendar"), params={"api_key": "SECRETVALUE"})).json() == {"ok": True}
    finally:
        site.close()
    lines = [rec.getMessage() for rec in caplog.records if rec.name == "app.services.http"]
    assert len(lines) == 1 and "GET 127.0.0.1/v0/calendar → 200" in lines[0]
    assert "SECRETVALUE" not in caplog.text and "api_key" not in caplog.text


async def test_an_outside_call_that_gets_no_answer_is_a_warning(caplog):
    from app.services import http
    caplog.set_level(logging.DEBUG)
    async with httpx.AsyncClient(transport=http.LoggingTransport()) as c:
        try:
            await c.get(f"http://127.0.0.1:{closed_port()}/v0/calendar")
        except httpx.ConnectError:
            pass
        else:
            raise AssertionError("a closed port answered")
    rec = next(rec for rec in caplog.records if rec.name == "app.services.http")
    assert rec.levelno == logging.WARNING and "failed after" in rec.getMessage() and "ConnectError" in rec.getMessage()


async def test_an_outside_error_answer_is_a_warning_with_its_body(caplog):
    from app.services import http
    site = Site()
    site.status["/v0/calendar"] = 500
    caplog.set_level(logging.DEBUG)
    try:
        async with httpx.AsyncClient(transport=http.LoggingTransport()) as c:
            r = await c.get(site.url("/v0/calendar"))
    finally:
        site.close()
    assert r.status_code == 500 and r.json() == {"error": "down"}
    rec = next(rec for rec in caplog.records if rec.name == "app.services.http")
    assert rec.levelno == logging.WARNING and "→ 500" in rec.getMessage() and '{"error": "down"}' in rec.getMessage()



# --- quiet fallbacks ----------------------------------------------------------------------------------------------------

async def test_an_ai_that_does_not_answer_is_a_warning(monkeypatch, caplog):
    from app.config import get_settings
    from app.services import llm
    s = get_settings()
    monkeypatch.setattr(s, "llm_base_url", f"http://127.0.0.1:{closed_port()}/v1")
    monkeypatch.setattr(s, "llm_model", "test-model")
    caplog.set_level(logging.DEBUG)
    verdict = await llm.same_show(name_zh="測試動畫", name_ja="テストアニメ", name_en=None, season=1, premiere=None, aliases=[],
                                  sample_titles=["[ANi] 測試動畫 - 01 [1080P]"])
    assert verdict is None
    rec = next(rec for rec in caplog.records if rec.name == "app.services.llm")
    assert rec.levelno == logging.WARNING and "waits for you" in rec.getMessage()


def test_a_pack_file_that_does_not_read_is_skipped_with_a_warning(tmp_path, caplog):
    import os
    from app.models import CollectionFile
    from app.services import collections
    (tmp_path / "Pack").mkdir()
    (tmp_path / "Pack" / "05.mkv").write_bytes(os.urandom(3 * 1024 * 1024))  # not a video
    f = CollectionFile(id=1, file_index=0, path="Pack/05.mkv", size_bytes=3 * 1024 * 1024, collection_file_role_code="episode")
    caplog.set_level(logging.DEBUG)
    out = collections.probe_files(12, tmp_path, [f])
    assert out[1]["probe"] is None
    rec = next(rec for rec in caplog.records if rec.name == "app.collection")
    assert rec.levelno == logging.WARNING and "Pack/05.mkv" in rec.getMessage()



# --- errors kept only on a row --------------------------------------------------------------------------------------

async def test_fetch_now_with_the_feed_down_is_in_the_log(caplog):
    from app.api import library as library_api
    from app.models import AnimeSeasonLink
    from tests.feed_server import FeedServer
    feeds = FeedServer()
    feeds.status["/down.xml"] = 503
    caplog.set_level(logging.DEBUG)
    try:
        link = AnimeSeasonLink(id=571, url=feeds.url("/down.xml"))
        await library_api._fetch_now(None, link)
    finally:
        feeds.close()
    assert link.error_reason_code == "feed_http_error"
    rec = next(rec for rec in caplog.records if rec.name == "app.api.library")
    assert rec.levelno == logging.WARNING and "link 571: RSS fetch failed: feed_http_error 503" in rec.getMessage()



# --- your actions ---------------------------------------------------------------------------------------------------

async def test_deleting_a_file_is_in_the_log_with_its_path(tmp_path, monkeypatch, caplog):
    from datetime import date
    from app.config import get_settings
    from app.db import SessionLocal
    from app.services import catalog
    from app.services.tvdb import TvdbEpisode
    media = tmp_path / "media"
    monkeypatch.setattr(get_settings(), "library_dir", media)
    file = media / "Show (2026) [tvdb-1]" / "Season 01" / "Show - S01E01 - One HDTV-1080p.mp4"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"x")
    async with SessionLocal() as session:
        anime = await catalog.ensure_anime(session, tmdb_id=999001, tvdb_id=999001, name_zh="測試動畫", name_original="テストアニメ",
                                           name_en="Test Anime", year=2026)
        await catalog.ensure_season(session, anime, 1, [TvdbEpisode(1, 1, "One", date(2026, 10, 4))])
        await session.commit()
        from sqlalchemy import select
        from app.models import AnimeEpisode
        ep = await session.scalar(select(AnimeEpisode))
        ep.anime_episode_state_code, ep.file_path = "in_library", str(file)
        await session.commit()
    caplog.set_level(logging.DEBUG)
    async with await app_client() as api:
        r = await api.delete(f"/api/episodes/{ep.id}/file")
    assert r.status_code == 200, r.text
    rec = next(rec for rec in caplog.records if rec.name == "app.api.library")
    assert rec.levelno == logging.INFO and f"ep {ep.id}: file deleted: {file}" in rec.getMessage()
    assert not file.exists()


async def test_a_saved_setting_is_in_the_log(caplog):
    caplog.set_level(logging.DEBUG)
    async with await app_client() as api:
        r = await api.patch("/api/settings", json={"seeding": {"ratio": 2.5, "days": 3}})
    assert r.status_code == 200, r.text
    rec = next(rec for rec in caplog.records if rec.name == "app.api.settings")
    assert rec.levelno == logging.INFO and "settings saved" in rec.getMessage() and "2.5" in rec.getMessage()
