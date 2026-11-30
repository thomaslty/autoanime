import psycopg
import pytest

REFERENCE = {
    "language": 3, "anime_status": 3, "anime_season_download_mode": 2, "anime_episode_state": 10,
    "anime_episode_event_type": 3, "release_source": 4, "torrent_state": 7, "subgroup_source": 3,
    "error_reason": 9, "data_migration_source": 2, "data_migration_state": 5,
}


def seed_show(db):
    anime = db.execute(
        "INSERT INTO anime (tmdb_id, tvdb_id, name_zh, name_original, first_air_year, overview, anime_status_code, library_folder) "
        "VALUES (283692, 459942, '一覺醒來就有了最強裝備跟太空船', '目覚めたら最強装備と宇宙船持ちだったので', 2026, '', 'continuing', "
        "'/media/Reborn as a Space Mercenary (2026) [tvdb-459942]') RETURNING id").fetchone()[0]
    season = db.execute("INSERT INTO anime_season (anime_id, season_number, download_mode_code) VALUES (%s, 1, 'auto') RETURNING id", (anime,)).fetchone()[0]
    eps = [db.execute("INSERT INTO anime_episode (anime_season_id, episode_number, anime_episode_state_code) VALUES (%s, %s, 'wanted') RETURNING id",
                      (season, n)).fetchone()[0] for n in (1, 2)]
    rel = db.execute(
        "INSERT INTO anime_season_release (anime_season_id, release_source_code, title, info_hash, magnet_uri, published_time) "
        "VALUES (%s, 'rss', '[ANi]  … - 01', 'fad5bcfbf72521d5fce81b11f2af400bd1973aa1', 'magnet:?xt=urn:btih:fad5bcfbf72521d5fce81b11f2af400bd1973aa1', now()) RETURNING id",
        (season,)).fetchone()[0]
    return anime, season, eps, rel


def test_reference_rows_are_seeded(db):
    for table, count in REFERENCE.items():
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == count, table
    assert db.execute("SELECT name FROM subgroup ORDER BY position LIMIT 2").fetchall() == [("ANi",), ("桜都字幕組",)]
    assert db.execute("SELECT ui_language_code, title_language_code FROM app_setting").fetchall() == [("en", "zh-TW")]


def test_seed_twice_adds_nothing(db):
    from app.bootstrap import BACKEND
    db.execute((BACKEND / "app" / "seed.sql").read_text())
    assert db.execute("SELECT count(*) FROM subgroup").fetchone()[0] == 9
    assert db.execute("SELECT count(*) FROM app_setting").fetchone()[0] == 1


def test_one_release_never_feeds_two_episodes(db):
    _, _, (ep1, ep2), rel = seed_show(db)
    db.execute("UPDATE anime_episode SET anime_season_release_id = %s WHERE id = %s", (rel, ep1))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("UPDATE anime_episode SET anime_season_release_id = %s WHERE id = %s", (rel, ep2))


def test_same_info_hash_twice_in_a_season_fails(db):
    _, season, _, _ = seed_show(db)
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("INSERT INTO anime_season_release (anime_season_id, release_source_code, title, info_hash, published_time) "
                   "VALUES (%s, 'rss', 'repeat', 'fad5bcfbf72521d5fce81b11f2af400bd1973aa1', now())", (season,))


def test_deleting_an_anime_removes_its_rows(db):
    anime, _, (ep1, _), rel = seed_show(db)
    db.execute("UPDATE anime_episode SET anime_season_release_id = %s WHERE id = %s", (rel, ep1))
    db.execute("INSERT INTO torrent (anime_season_release_id, torrent_state_code, save_path) VALUES (%s, 'downloading', '/downloads')", (rel,))
    db.execute("DELETE FROM anime WHERE id = %s", (anime,))
    for table in ("anime_season", "anime_episode", "anime_season_release", "torrent"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, table


def test_unknown_code_is_refused(db):
    anime, *_ = seed_show(db)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute("INSERT INTO anime_season (anime_id, season_number, download_mode_code) VALUES (%s, 2, 'sometimes')", (anime,))
