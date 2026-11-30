-- Reference rows, preset subgroups and the one app_setting row. Run on every start; inserts only what is missing.

INSERT INTO language (code, label_en, label_zh_tw) VALUES
  ('en', 'English', 'English'),
  ('zh-TW', 'Traditional Chinese', '繁體中文'),
  ('ja', 'Japanese (original)', '日本語（原名）')
ON CONFLICT (code) DO NOTHING;

INSERT INTO anime_status (code, label_en, label_zh_tw) VALUES
  ('continuing', 'Continuing', '連載中'),
  ('ended', 'Ended', '已完結'),
  ('upcoming', 'Upcoming', '未開播')
ON CONFLICT (code) DO NOTHING;

INSERT INTO anime_season_download_mode (code, label_en, label_zh_tw) VALUES
  ('auto', 'Auto', '自動'),
  ('manual', 'Manual', '手動')
ON CONFLICT (code) DO NOTHING;

INSERT INTO anime_episode_state (code, label_en, label_zh_tw) VALUES
  ('not_aired', 'Not aired', '未播出'),
  ('wanted', 'Wanted', '等待資源'),
  ('available', 'Available', '可下載'),
  ('queued', 'Queued', '排隊中'),
  ('downloading', 'Downloading', '下載中'),
  ('importing', 'Importing', '入庫中'),
  ('in_library', 'In library', '已入庫'),
  ('removed', 'Removed', '已移除'),
  ('skipped', 'Skipped', '已略過'),
  ('failed', 'Failed', '失敗')
ON CONFLICT (code) DO NOTHING;

INSERT INTO anime_episode_event_type (code, label_en, label_zh_tw) VALUES
  ('release_replaced', 'Release replaced', '換了資源'),
  ('file_deleted', 'File deleted', '檔案已刪除'),
  ('imported_duplicate', 'Duplicate merged on import', '匯入時合併重複下載')
ON CONFLICT (code) DO NOTHING;

INSERT INTO release_source (code, label_en, label_zh_tw) VALUES
  ('rss', 'RSS link', 'RSS 連結'),
  ('search', 'Search', '搜尋'),
  ('magnet', 'Pasted magnet', '貼上的磁力連結'),
  ('torrent', 'Uploaded .torrent', '上傳的種子檔')
ON CONFLICT (code) DO NOTHING;

INSERT INTO torrent_state (code, label_en, label_zh_tw) VALUES
  ('metadata', 'Getting metadata', '取得資訊中'),
  ('queued', 'Queued', '排隊中'),
  ('downloading', 'Downloading', '下載中'),
  ('paused', 'Paused', '已暫停'),
  ('seeding', 'Seeding', '做種中'),
  ('finished', 'Finished', '已完成'),
  ('error', 'Error', '錯誤')
ON CONFLICT (code) DO NOTHING;

INSERT INTO subgroup_source (code, label_en, label_zh_tw) VALUES
  ('preset', 'Preset rule', '預設規則'),
  ('manual', 'Added by you', '手動新增'),
  ('learned', 'Learned from a download', '從下載學到')
ON CONFLICT (code) DO NOTHING;

INSERT INTO error_reason (code, label_en, label_zh_tw) VALUES
  ('feed_http_error', 'Feed fetch failed', 'RSS 抓取失敗'),
  ('feed_unreachable', 'Feed did not answer', 'RSS 沒有回應'),
  ('disk_write_failed', 'Could not write the download', '無法寫入下載'),
  ('torrent_error', 'Torrent error', '種子錯誤'),
  ('copy_failed', 'Could not copy into the library', '無法複製到媒體庫'),
  ('sonarr_unreachable', 'Sonarr did not answer', 'Sonarr 沒有回應'),
  ('legacy_import_failed', 'Old data import failed', '舊資料匯入失敗'),
  ('library_unreachable', 'The library folder is not reachable', '媒體庫連不上'),
  ('tmdb_unreachable', 'TMDB did not answer', 'TMDB 沒有回應')
ON CONFLICT (code) DO NOTHING;

INSERT INTO data_migration_source (code, label_en, label_zh_tw) VALUES
  ('autoanime', 'Old AutoAnime', '舊版 AutoAnime'),
  ('sonarr', 'Sonarr', 'Sonarr')
ON CONFLICT (code) DO NOTHING;

INSERT INTO data_migration_state (code, label_en, label_zh_tw) VALUES
  ('waiting', 'Waiting', '等待中'),
  ('running', 'Running', '匯入中'),
  ('failed', 'Failed', '失敗'),
  ('done', 'Done', '完成'),
  ('skipped', 'Skipped', '略過')
ON CONFLICT (code) DO NOTHING;

-- Preset subgroups, in priority order; dmhy team ids checked on 2026-11-30.
INSERT INTO subgroup (position, name, name_pattern, dmhy_team_id, subgroup_source_code, language_label, sample_title)
SELECT * FROM (VALUES
  (1, 'ANi', '^\[ANi\]', 816, 'preset', '繁體', '[ANi]  轉生哥布林有問題嗎？ - 08 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]'),
  (2, '桜都字幕組', '^[【\[]桜都字幕[组組]', 619, 'preset', '繁體內嵌', '[桜都字幕组] 无职转生 第三季 / Mushoku Tensei III [12][1080P][繁体内嵌]'),
  (3, '喵萌奶茶屋', '^[【\[]喵萌奶茶屋[】\]]', 669, 'preset', '繁日雙語', '【喵萌奶茶屋】★04月新番★[殺手青春 / KILL BLUE / Kill Ao][12][1080p][繁日雙語]'),
  (4, 'LoliHouse', '^\[(?:[^\]]*&)?LoliHouse\]', 657, 'preset', '簡繁內封', '[LoliHouse] Kusuriya no Hitorigoto - 37 [WebRip 1080p HEVC-10bit AAC][簡繁內封字幕]'),
  (5, '北宇治字幕組', '^[【\[]北宇治字幕[组組]', NULL::int, 'preset', '繁日內嵌', NULL),
  (6, 'Skymoon-Raws', '^\[Skymoon-Raws\]', NULL::int, 'preset', '繁體 (ViuTV)', '[Skymoon-Raws] 怒火雞頭 / Rooster Fighter - 12 [ViuTV][WEB-DL][CHT][1080p][AVC AAC]'),
  (7, '百冬練習組', '^[【\[]百冬[练練]習[组組]', 821, 'preset', '繁體', NULL),
  (8, '綠茶字幕組', '^\[[绿綠]茶字幕[组組]\]', 867, 'preset', '繁日內嵌', NULL),
  (9, '六四位元字幕組', '^六四位元字幕[组組]', 883, 'preset', '繁體', '六四位元字幕組★與暗黑召喚師秘密戀愛中 Dark Summoner to Dekiteiru★08★1920x1080★AVC AAC MP4★繁體中文')
) AS v(position, name, name_pattern, dmhy_team_id, subgroup_source_code, language_label, sample_title)
WHERE NOT EXISTS (SELECT 1 FROM subgroup);

INSERT INTO app_setting (ui_language_code, title_language_code, late_night_as_next_day, max_active_downloads,
  download_limit_kbps, upload_limit_kbps, listen_port, seeding_ratio, seeding_days, feed_interval_minutes,
  preferred_resolution, prefer_traditional, prefer_avc, llm_enabled)
SELECT 'en', 'zh-TW', false, 3, 0, 2048, 6881, 1.00, 7, 15, '1080P', true, true, true
WHERE NOT EXISTS (SELECT 1 FROM app_setting);
