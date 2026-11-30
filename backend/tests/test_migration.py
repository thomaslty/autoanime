"""First-start migration: the old AutoAnime tables (series #241 and #242 from the server), then Sonarr, GET only."""
import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.db import SessionLocal
from app.models import Anime, AnimeEpisode, AnimeSeason, AnimeSeasonLink, AnimeSeasonRelease, DataMigrationStep
from app.services import migration, tmdb
from tests.factories import TAIKONG

LEGACY = Path(__file__).parent / "data" / "legacy_241_242.sql"
GOBLIN = "轉生哥布林有問題嗎？"
TAIKONG_FOLDER = "Reborn as a Space Mercenary - I Woke Up Piloting the Strongest Starship! (2026) [tvdb-459942]"
DRESSUP_FOLDER = "My Dress-Up Darling (2022) [tvdb-401233]"
ZH = {283692: TAIKONG, 316694: GOBLIN, 123249: "戀上換裝娃娃"}


@pytest.fixture
def media(tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "library_dir", tmp_path / "media")
    monkeypatch.setattr(s, "tmdb_api_key", "test")
    monkeypatch.setattr(s, "migrate_sonarr_url", "")
    (tmp_path / "media").mkdir()

    async def details(tmdb_id):
        return tmdb.TmdbShow(tmdb_id=tmdb_id, name_zh=ZH.get(tmdb_id, "某動畫"), name_original="原名", name_en=None, first_air_year=2026,
                             first_air_date=None, overview="簡介", poster_url=f"https://image.tmdb.org/t/p/w342/{tmdb_id}.jpg", animation=True)

    monkeypatch.setattr(tmdb, "details", details)
    return tmp_path / "media"


@pytest.fixture
def legacy(db):
    db.execute(LEGACY.read_text())
    yield
    for t in migration.LEGACY_TABLES:
        db.execute(f'DROP TABLE IF EXISTS "{t}" CASCADE')
        db.execute(f'DROP TABLE IF EXISTS "legacy_{t}" CASCADE')


class FakeSonarr:
    """Sonarr's three GET endpoints from a dict; any other method is recorded and refused."""

    def __init__(self, series, episodes, files):
        self.series, self.episodes, self.files, self.methods = series, episodes, files, []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, body, code=200):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def do_GET(self):
                fake.methods.append(("GET", self.headers.get("X-Api-Key")))
                url = urlparse(self.path)
                sid = int(parse_qs(url.query).get("seriesId", ["0"])[0])
                body = {"/api/v3/series": fake.series, "/api/v3/episode": fake.episodes.get(sid, []),
                        "/api/v3/episodefile": fake.files.get(sid, [])}.get(url.path)
                self._send(body if body is not None else {}, 200 if body is not None else 404)

            def do_POST(self):
                fake.methods.append(("POST", None))
                self._send({}, 405)

            do_PUT = do_DELETE = do_POST

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def sonarr_show(sid, tmdb_id, tvdb_id, title, year, folder, status, episodes):
    """episodes: (season, number, has_file)"""
    path = f"/homelab/anime/{folder}"
    eps, files = [], []
    for i, (season, number, has_file) in enumerate(episodes, 1):
        file_id = sid * 1000 + i if has_file else 0
        eps.append({"id": file_id or sid * 1000 + 500 + i, "seriesId": sid, "seasonNumber": season, "episodeNumber": number,
                    "title": f"Episode {number}", "airDate": "2022-01-09", "hasFile": has_file, "monitored": season > 0,
                    "episodeFileId": file_id})
        if has_file:
            files.append({"id": file_id, "seriesId": sid, "seasonNumber": season, "path": f"{path}/Season {season:02d}/e{season}x{number}.mkv",
                          "relativePath": f"Season {season:02d}/e{season}x{number}.mkv", "size": 10})
    series = {"id": sid, "title": title, "tvdbId": tvdb_id, "tmdbId": tmdb_id, "year": year, "path": path, "status": status,
              "statistics": {"episodeFileCount": len(files)}}
    return series, eps, files


def place(media: Path, folder: str, files: list[dict]) -> None:
    for f in files:
        p = media / folder / f["relativePath"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 10)


async def step(source):
    async with SessionLocal() as session:
        return await session.scalar(select(DataMigrationStep).where(DataMigrationStep.data_migration_source_code == source))


async def test_old_tables_import_as_two_shows_with_links_then_are_renamed(media, legacy, db):
    assert await migration.run_pending() is None
    async with SessionLocal() as session:
        animes = {a.tmdb_id: a for a in (await session.scalars(select(Anime))).all()}
        assert set(animes) == {283692, 316694}
        taikong, goblin = animes[283692], animes[316694]
        assert taikong.name_zh == TAIKONG and taikong.name_en.startswith("Reborn as a Space Mercenary")
        assert taikong.library_folder == str(media / TAIKONG_FOLDER)
        assert goblin.library_folder.endswith("So What's Wrong with Getting Reborn as a Goblin! (2026) [tvdb-475306]")
        seasons = {(s.anime_id, s.season_number): s for s in (await session.scalars(select(AnimeSeason))).all()}
        assert sorted(n for a, n in seasons if a == goblin.id) == [0, 1]
        s1 = seasons[(taikong.id, 1)]
        assert s1.download_mode_code == "auto" and s1.episode_offset == 0
        link = await session.scalar(select(AnimeSeasonLink).where(AnimeSeasonLink.anime_season_id == s1.id))
        assert link.keyword == "ani 太空船" and link.url.endswith("keyword=ani+%E5%A4%AA%E7%A9%BA%E8%88%B9")
        assert link.episode_filter.startswith(TAIKONG + " - :ep:")
        states = dict((await session.execute(select(AnimeEpisode.anime_episode_state_code, func.count()).join(AnimeSeason)
                                             .where(AnimeSeason.anime_id == taikong.id).group_by(AnimeEpisode.anime_episode_state_code))).all())
        assert states["in_library"] == 9
        owned = (await session.scalars(select(AnimeEpisode).join(AnimeSeason).where(
            AnimeSeason.anime_id == taikong.id, AnimeEpisode.anime_episode_state_code == "in_library"))).all()
        assert all(e.anime_season_release_id for e in owned)
        rel = await session.get(AnimeSeasonRelease, owned[0].anime_season_release_id)
        assert rel.anime_season_link_id == link.id and rel.title.startswith("[ANi]")
        special = await session.scalar(select(AnimeEpisode).where(AnimeEpisode.anime_season_id == seasons[(goblin.id, 0)].id))
        assert special.anime_episode_state_code == "skipped"
    tables = {r[0] for r in db.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}
    assert "series" not in tables and {"legacy_series", "legacy_rss_config", "legacy_downloads"} <= tables
    s = await step("autoanime")
    assert (s.data_migration_state_code, s.shows_total, s.shows_added, s.links_imported, s.episodes_imported) == ("done", 2, 2, 2, 26)
    assert (await step("sonarr")).data_migration_state_code == "skipped"


async def test_a_second_start_changes_nothing(media, legacy):
    await migration.run_pending()
    first = (await step("sonarr")).updated_time
    await migration.start()
    assert migration._task is None or migration._task.done()
    assert await migration.run_pending() is None
    assert (await step("sonarr")).updated_time == first
    async with SessionLocal() as session:
        assert await session.scalar(select(func.count()).select_from(Anime)) == 2


async def test_without_old_tables_the_step_is_done_with_nothing(media):
    assert await migration.run_pending() is None
    s = await step("autoanime")
    assert s.data_migration_state_code == "done" and s.shows_total == 0
    async with SessionLocal() as session:
        assert await session.scalar(select(func.count()).select_from(Anime)) == 0


async def test_sonarr_adds_missing_shows_and_files_on_media_decide_ownership(media, legacy, monkeypatch):
    taikong, t_eps, t_files = sonarr_show(389, 283692, 459942, "Reborn as a Space Mercenary: I Woke Up Piloting the Strongest Starship!", 2026,
                                          TAIKONG_FOLDER, "continuing", [(1, n, n <= 9) for n in range(1, 14)])
    dressup, d_eps, d_files = sonarr_show(324, 123249, 401233, "My Dress-Up Darling", 2022, DRESSUP_FOLDER, "ended",
                                          [(1, n, True) for n in range(1, 13)] + [(2, n, False) for n in range(1, 13)])
    place(media, TAIKONG_FOLDER, t_files[:8])           # episode 9's file is not on /media
    place(media, DRESSUP_FOLDER, d_files)
    sonarr = FakeSonarr([taikong, dressup], {389: t_eps, 324: d_eps}, {389: t_files, 324: d_files})
    monkeypatch.setattr(get_settings(), "migrate_sonarr_url", sonarr.url)
    monkeypatch.setattr(get_settings(), "migrate_sonarr_api_key", "key")
    try:
        assert await migration.run_pending() is None
    finally:
        sonarr.close()
    assert sonarr.methods and all(m == ("GET", "key") for m in sonarr.methods)
    s = await step("sonarr")
    assert (s.data_migration_state_code, s.shows_total, s.shows_added, s.shows_updated) == ("done", 2, 1, 1)
    async with SessionLocal() as session:
        dress = await session.scalar(select(Anime).where(Anime.tmdb_id == 123249))
        assert dress.name_zh == "戀上換裝娃娃" and dress.anime_status_code == "ended" and dress.library_folder == str(media / DRESSUP_FOLDER)
        by_season = dict((await session.execute(select(AnimeSeason.season_number, func.count()).join(AnimeEpisode)
                                                .where(AnimeSeason.anime_id == dress.id, AnimeEpisode.anime_episode_state_code == "in_library")
                                                .group_by(AnimeSeason.season_number))).all())
        assert by_season == {1: 12}
        assert {s.season_number for s in (await session.scalars(select(AnimeSeason).where(AnimeSeason.anime_id == dress.id))).all()} == {1, 2}
        ep1 = await session.scalar(select(AnimeEpisode).join(AnimeSeason).where(AnimeSeason.anime_id == dress.id, AnimeEpisode.episode_number == 1,
                                                                               AnimeSeason.season_number == 1))
        assert ep1.file_path == str(media / DRESSUP_FOLDER / "Season 01" / "e1x1.mkv") and ep1.file_size_bytes == 10
        tk = await session.scalar(select(Anime).where(Anime.tmdb_id == 283692))
        states = {e.episode_number: e.anime_episode_state_code for e in (await session.scalars(
            select(AnimeEpisode).join(AnimeSeason).where(AnimeSeason.anime_id == tk.id, AnimeSeason.season_number == 1))).all()}
        assert [states[n] for n in range(1, 9)] == ["in_library"] * 8 and states[9] == "removed"


async def test_sonarr_down_fails_and_retries_then_finishes(media, monkeypatch):
    sonarr = FakeSonarr([], {}, {})
    url = sonarr.url
    sonarr.close()
    monkeypatch.setattr(get_settings(), "migrate_sonarr_url", url)
    wait = await migration.run_pending()
    assert wait == 60
    s = await step("sonarr")
    assert s.data_migration_state_code == "failed" and s.error_reason_code == "sonarr_unreachable"
    assert s.next_retry_time - datetime.now(timezone.utc) > timedelta(seconds=50)
    assert 0 < await migration.run_pending() <= 60                              # not due yet: nothing runs
    show, eps, files = sonarr_show(324, 123249, 401233, "My Dress-Up Darling", 2022, DRESSUP_FOLDER, "ended", [(1, 1, True)])
    place(media, DRESSUP_FOLDER, files)
    back = FakeSonarr([show], {324: eps}, {324: files})
    monkeypatch.setattr(get_settings(), "migrate_sonarr_url", back.url)
    try:
        await migration.retry_now()
        await migration._task
    finally:
        back.close()
    s = await step("sonarr")
    assert s.data_migration_state_code == "done" and s.error_reason_code is None and s.shows_added == 1
