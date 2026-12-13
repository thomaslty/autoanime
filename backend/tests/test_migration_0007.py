"""Migration 0007 moves each Schedule tile link from anime_season into anime_tvdb_season before it drops the column."""
import re
import uuid

import psycopg
from alembic import command
from alembic.config import Config

from app.bootstrap import BACKEND
from tests.conftest import ADMIN_URL


def test_migration_0007_moves_tile_links_with_their_episode_counts():
    name = f"autoanime_m_{uuid.uuid4().hex[:8]}"
    url = ADMIN_URL.rsplit("/", 1)[0] + f"/{name}"
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["url"] = url.replace("postgresql://", "postgresql+psycopg://", 1)
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    try:
        command.upgrade(cfg, "0006")
        with psycopg.connect(url, autocommit=True) as db:
            # seed.sql is written for the newest schema: its storage rows wait for 0008, its subtitle_choice rows for 0009 and
            # its app_user_role and anime_request_state rows for 0010, which make those tables
            db.execute(re.sub(r"INSERT INTO (storage|subtitle_choice|app_user_role|anime_request_state) .*?;\n", "", (BACKEND / "app" / "seed.sql").read_text(), flags=re.S))
            anime = db.execute(
                "INSERT INTO anime (tmdb_id, tvdb_id, name_zh, name_original, first_air_year, overview, anime_status_code, library_folder) "
                "VALUES (219651, 453694, '野生的大魔王出現了！', '野生のラスボスが現れた！', 2023, '', 'continuing', "
                "'/media/Wild Last Boss Appeared! (2023) [tvdb-453694]') RETURNING id").fetchone()[0]
            linked = db.execute("INSERT INTO anime_season (anime_id, season_number, download_mode_code, bangumi_subject_id) "
                                "VALUES (%s, 2, 'auto', 616808) RETURNING id", (anime,)).fetchone()[0]
            db.execute("INSERT INTO anime_season (anime_id, season_number, download_mode_code) VALUES (%s, 3, 'manual')", (anime,))
            for n, day in ((1, "2026-10-03"), (2, "2026-10-10"), (3, None)):
                db.execute("INSERT INTO anime_episode (anime_season_id, episode_number, air_date, anime_episode_state_code) "
                           "VALUES (%s, %s, %s, 'wanted')", (linked, n, day))
        command.upgrade(cfg, "head")
        with psycopg.connect(url, autocommit=True) as db:
            rows = db.execute("SELECT anime_id, season_number, episode_count, first_air_date::text, bangumi_subject_id "
                              "FROM anime_tvdb_season").fetchall()
            assert rows == [(anime, 2, 3, "2026-10-03", 616808)]
            cols = {r[0] for r in db.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'anime_season'")}
            assert "bangumi_subject_id" not in cols
        command.downgrade(cfg, "0006")
        with psycopg.connect(url, autocommit=True) as db:
            assert db.execute("SELECT season_number, bangumi_subject_id FROM anime_season ORDER BY season_number").fetchall() == [(2, 616808), (3, None)]
    finally:
        with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
