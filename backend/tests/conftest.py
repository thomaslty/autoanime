import os
import uuid

import psycopg
import pytest

ADMIN_URL = os.environ.get("TEST_ADMIN_DATABASE_URL", "postgresql://autoanime:autoanime@127.0.0.1:55432/autoanime_test")
TEST_DB = f"autoanime_t_{uuid.uuid4().hex[:8]}"
TEST_URL = ADMIN_URL.rsplit("/", 1)[0] + f"/{TEST_DB}"
os.environ["DATABASE_URL"] = TEST_URL
os.environ["START_ENGINE"] = "false"
os.environ["START_WORKER"] = "false"
os.environ["RUN_MIGRATION"] = "false"

DATA_TABLES = (
    "anime_episode_media_check, anime_episode_media, collection_file_subtitle, collection_file, collection, "
    "anime_episode_event, torrent, anime_season_release, anime_season_link, anime_episode, anime_alias, anime_tvdb_season, anime_season, anime, "
    "bangumi_season_subject, bangumi_season, bangumi_subject, "
    "bangumi_data_season_item, bangumi_data_season, bangumi_data_item, acgsecrets_season_anime, acgsecrets_season, acgsecrets_anime, "
    "syoboi_quarter_title, syoboi_quarter, syoboi_title, "
    "subgroup, app_setting, data_migration_step, storage_outage, procrastinate_events, procrastinate_jobs"
)


def pytest_sessionstart(session):
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    from app.bootstrap import upgrade_and_seed

    upgrade_and_seed(TEST_URL)


def pytest_sessionfinish(session, exitstatus):
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)')


@pytest.fixture(autouse=True)
def clean_db():
    """Every test starts from the seed: reference rows, preset subgroups, one app_setting row."""
    from app.bootstrap import BACKEND

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute(f"TRUNCATE {DATA_TABLES} RESTART IDENTITY CASCADE")
        conn.execute((BACKEND / "app" / "seed.sql").read_text())
    yield


@pytest.fixture(autouse=True)
def own_library(tmp_path_factory, monkeypatch):
    """Every test has its own /media with one file in it, so a test that sets none is not read as a lost share."""
    from app.config import get_settings

    root = tmp_path_factory.mktemp("library")
    (root / "library.txt").write_text("not a show")
    monkeypatch.setattr(get_settings(), "library_dir", root)
    return root


@pytest.fixture(autouse=True)
def no_daily_bangumi_data(monkeypatch):
    """A worker started in the 10 minutes after a quarter hour runs tick_bangumi_data too: it gets no answer, never the real
    8 MB file. `sites` gives it a local one."""
    from app.services import bangumi_data

    monkeypatch.setattr(bangumi_data, "DATA_URL", "http://127.0.0.1:9/data.json")


@pytest.fixture
def sites(monkeypatch, no_daily_bangumi_data):
    """The four Schedule sites on one local server; bgm.tv answers its "Can not connect to MySQL server" page until a
    test clears sites.mysql."""
    from app.services import acgsecrets, bangumi, bangumi_data, syoboi
    from tests.schedule_sites_server import SitesServer

    server = SitesServer()
    monkeypatch.setattr(bangumi, "BASE", server.url)
    monkeypatch.setattr(bangumi_data, "DATA_URL", f"{server.url}/npm/bangumi-data@0.3/dist/data.json")
    monkeypatch.setattr(acgsecrets, "BASE", server.url)
    monkeypatch.setattr(syoboi, "BASE", server.url)
    yield server
    server.close()


@pytest.fixture
def db():
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        yield conn


@pytest.fixture
async def session():
    from app.db import SessionLocal

    async with SessionLocal() as s:
        yield s
