import psycopg
import pytest

REFERENCE = {
    "language": 3, "anime_status": 3, "anime_season_download_mode": 2, "anime_episode_state": 14,
    "anime_episode_event_type": 4, "release_source": 5, "torrent_state": 7, "subgroup_source": 3,
    "error_reason": 18, "storage": 2, "data_migration_source": 2, "data_migration_state": 5,
    "collection_state": 7, "collection_step": 4, "collection_file_role": 7, "collection_file_state": 11,
    "subtitle_source": 3, "subtitle_language": 3, "decision_maker": 3, "media_plan": 5, "convert_step": 4,
    "media_check_type": 3, "media_check_skip_reason": 2, "app_user_role": 2, "anime_request_state": 3,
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


SITE_TABLES = {
    "bangumi_data": ("bangumi_data_season", "bangumi_data_item", "bangumi_data_season_item"),
    "acgsecrets": ("acgsecrets_season", "acgsecrets_anime", "acgsecrets_season_anime"),
    "syoboi": ("syoboi_quarter", "syoboi_title", "syoboi_quarter_title"),
}


def test_each_schedule_site_keeps_its_own_rows_beside_bgm_tvs(db):
    db.execute("INSERT INTO bangumi_subject (id, name_zh, name_ja) VALUES (568244, '藥屋少女的呢喃 第三季', '薬屋のひとりごと 第3期')")
    db.execute("INSERT INTO acgsecrets_anime (id, bangumi_subject_id, syoboi_title_id, name_zh, name_ja, premiere_date) "
               "VALUES (2279, 568244, 8025, '藥師少女的獨語 第三季 前半', '薬屋のひとりごと 第3期 第1クール', '2026-10-02')")
    season = db.execute("INSERT INTO acgsecrets_season (year, month) VALUES (2026, 10) RETURNING id").fetchone()[0]
    db.execute("INSERT INTO acgsecrets_season_anime (acgsecrets_season_id, acgsecrets_anime_id, position) VALUES (%s, 2279, 1)", (season,))
    db.execute("INSERT INTO bangumi_data_item (bangumi_subject_id, name_ja, name_zh, begin_time) "
               "VALUES (568244, '薬屋のひとりごと 第3期', '藥師少女的獨語 第三季', '2026-10-02 14:00+00')")
    db.execute("INSERT INTO syoboi_title (id, bangumi_subject_id, name_ja, premiere_date) VALUES (8025, 568244, '薬屋のひとりごと(第3期)', '2026-10-02')")
    names = [db.execute(f"SELECT name_zh FROM {t} WHERE {c} = 568244").fetchone()[0]
             for t, c in (("bangumi_subject", "id"), ("acgsecrets_anime", "bangumi_subject_id"), ("bangumi_data_item", "bangumi_subject_id"))]
    assert names == ["藥屋少女的呢喃 第三季", "藥師少女的獨語 第三季 前半", "藥師少女的獨語 第三季"]
    db.execute("DELETE FROM acgsecrets_season WHERE id = %s", (season,))
    assert db.execute("SELECT count(*) FROM acgsecrets_season_anime").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM acgsecrets_anime").fetchone()[0] == 1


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


def test_a_show_keeps_one_row_per_tvdb_season_and_a_tile_links_one_season_only(db):
    anime, *_ = seed_show(db)
    db.execute("INSERT INTO anime_tvdb_season (anime_id, season_number, episode_count, first_air_date, bangumi_subject_id) "
               "VALUES (%s, 1, 13, '2026-10-04', 657656), (%s, 2, 12, NULL, NULL)", (anime, anime))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("INSERT INTO anime_tvdb_season (anime_id, season_number, episode_count) VALUES (%s, 1, 13)", (anime,))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("UPDATE anime_tvdb_season SET bangumi_subject_id = 657656 WHERE season_number = 2")
    db.execute("DELETE FROM anime WHERE id = %s", (anime,))
    assert db.execute("SELECT count(*) FROM anime_tvdb_season").fetchone()[0] == 0


def test_unknown_code_is_refused(db):
    anime, *_ = seed_show(db)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute("INSERT INTO anime_season (anime_id, season_number, download_mode_code) VALUES (%s, 2, 'sometimes')", (anime,))


def seed_collection(db):
    _, season, (ep1, _), _ = seed_show(db)
    rel = db.execute(
        "INSERT INTO anime_season_release (anime_season_id, release_source_code, title, info_hash, published_time) "
        "VALUES (%s, 'collection', '[LoliHouse] BLEACH Sennen Kessen-hen [27-50 合集]', '9a2fb177e30dd4018dd404e86ab126932fe51941', now()) "
        "RETURNING id", (season,)).fetchone()[0]
    col = db.execute("INSERT INTO collection (anime_season_release_id, collection_state_code, season_decision_maker_code, season_confidence) "
                     "VALUES (%s, 'ready', 'llm', 0.93) RETURNING id", (rel,)).fetchone()[0]
    f = db.execute("INSERT INTO collection_file (collection_id, file_index, path, size_bytes, collection_file_role_code, episode_number, "
                   "collection_file_state_code) VALUES (%s, 2, 'BLEACH - 29.mkv', 422996787, 'episode', 29, 'planned') RETURNING id",
                   (col,)).fetchone()[0]
    opt = db.execute("INSERT INTO collection_file_subtitle (collection_file_id, subtitle_source_code, subtitle_language_code, track_number, title) "
                     "VALUES (%s, 'track', 'zh-Hant', 3, '繁體中文') RETURNING id", (f,)).fetchone()[0]
    db.execute("UPDATE collection_file SET suggested_collection_file_subtitle_id = %s, chosen_collection_file_subtitle_id = %s, "
               "anime_episode_id = %s WHERE id = %s", (opt, opt, ep1, f))
    return rel, col, f, opt, ep1


def test_a_collection_keeps_its_files_and_their_subtitles(db):
    _, col, f, opt, ep1 = seed_collection(db)
    row = db.execute("SELECT cf.episode_number, s.track_number, s.subtitle_language_code FROM collection_file cf "
                     "JOIN collection_file_subtitle s ON s.id = cf.chosen_collection_file_subtitle_id WHERE cf.collection_id = %s", (col,)).fetchone()
    assert row == (29, 3, "zh-Hant")


def test_removing_a_collection_removes_its_files_and_options_but_not_the_episode(db):
    rel, col, f, opt, ep1 = seed_collection(db)
    db.execute("DELETE FROM collection WHERE id = %s", (col,))
    for table in ("collection_file", "collection_file_subtitle"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, table
    assert db.execute("SELECT count(*) FROM anime_episode WHERE id = %s", (ep1,)).fetchone()[0] == 1


def test_one_episode_has_one_media_row_with_one_check_of_each_type(db):
    _, _, (ep1, _), _ = seed_show(db)
    m = db.execute("INSERT INTO anime_episode_media (anime_episode_id, source_path, video_codec, video_bit_depth, media_plan_code) "
                   "VALUES (%s, '/downloads/x.mkv', 'hevc', 10, 'burn_in') RETURNING id", (ep1,)).fetchone()[0]
    db.execute("INSERT INTO anime_episode_media_check (anime_episode_media_id, media_check_type_code, passed, decision_maker_code, "
               "sync_offset_seconds, sync_match) VALUES (%s, 'sync', false, 'code', 1.5, 0.41)", (m,))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("INSERT INTO anime_episode_media_check (anime_episode_media_id, media_check_type_code, passed, decision_maker_code) "
                   "VALUES (%s, 'sync', true, 'code')", (m,))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("INSERT INTO anime_episode_media (anime_episode_id, source_path, video_codec, video_bit_depth, media_plan_code) "
                   "VALUES (%s, '/downloads/y.mkv', 'h264', 8, 'none')", (ep1,))


def test_storage_has_media_and_downloads(db):
    rows = db.execute("SELECT code, label_en FROM storage ORDER BY code").fetchall()
    assert rows == [("downloads", "/downloads folder"), ("media", "/media library")]
    codes = {r[0] for r in db.execute("SELECT code FROM error_reason WHERE code IN ('downloads_unreachable', 'download_damaged')")}
    assert codes == {"downloads_unreachable", "download_damaged"}


def test_an_outage_needs_a_known_storage(db):
    db.execute("INSERT INTO storage_outage (storage_code, error_message) VALUES ('media', 'Host is down (errno 112)')")
    row = db.execute("SELECT restored, created_time = updated_time FROM storage_outage").fetchone()
    assert row == (False, True)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute("INSERT INTO storage_outage (storage_code, error_message) VALUES ('nas', 'no answer in 10 s')")


def test_a_request_keeps_its_show_and_goes_with_the_person_who_asked(db):
    db.execute("INSERT INTO bangumi_subject (id, name_zh, name_ja) VALUES (511936, '羅梅莉亞戰記', 'ロメリア戦記')")
    user = db.execute("INSERT INTO app_user (subject, name, email, app_user_role_code, ui_language_code) "
                      "VALUES ('41ab9c07', 'Ling Chen', NULL, 'user', 'zh-TW') RETURNING id").fetchone()[0]
    db.execute("INSERT INTO app_user_session (app_user_id, token_hash, expires_time) VALUES (%s, 'b07e4d', now() + interval '7 days')", (user,))
    first = db.execute("INSERT INTO anime_request (app_user_id, anime_request_state_code) VALUES (%s, 'waiting') RETURNING id", (user,)).fetchone()[0]
    db.execute("INSERT INTO anime_request_bangumi_subject (anime_request_id, bangumi_subject_id) VALUES (%s, 511936)", (first,))
    second = db.execute("INSERT INTO anime_request (app_user_id, anime_request_state_code) VALUES (%s, 'waiting') RETURNING id", (user,)).fetchone()[0]
    db.execute("INSERT INTO anime_request_tmdb_show (anime_request_id, tmdb_id, name_zh, name_original, first_air_year, poster_path) "
               "VALUES (%s, 207784, '迷宮飯', 'ダンジョン飯', 2024, NULL)", (second,))
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute("INSERT INTO anime_request (app_user_id, anime_request_state_code) VALUES (%s, 'cancelled')", (user,))
    db.execute("DELETE FROM app_user WHERE id = %s", (user,))
    for table in ("app_user_session", "anime_request", "anime_request_bangumi_subject", "anime_request_tmdb_show"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, table
