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
  ('failed', 'Failed', '失敗'),
  ('checking', 'Checking', '檢查中'),
  ('waiting_convert', 'Waiting to convert', '等待轉檔'),
  ('converting', 'Converting', '轉檔中'),
  ('needs_review', 'Needs you', '需要你')
ON CONFLICT (code) DO NOTHING;

INSERT INTO anime_episode_event_type (code, label_en, label_zh_tw) VALUES
  ('release_replaced', 'Release replaced', '換了資源'),
  ('file_deleted', 'File deleted', '檔案已刪除'),
  ('imported_duplicate', 'Duplicate merged on import', '匯入時合併重複下載'),
  ('kept_as_is', 'Kept as it is', '保留原樣')
ON CONFLICT (code) DO NOTHING;

INSERT INTO release_source (code, label_en, label_zh_tw) VALUES
  ('rss', 'RSS link', 'RSS 連結'),
  ('search', 'Search', '搜尋'),
  ('magnet', 'Pasted magnet', '貼上的磁力連結'),
  ('torrent', 'Uploaded .torrent', '上傳的種子檔'),
  ('collection', 'Collection', '合集')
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
  ('tmdb_unreachable', 'TMDB did not answer', 'TMDB 沒有回應'),
  ('zhconvert_unreachable', '繁化姬 did not answer', '繁化姬沒有回應'),
  ('convert_failed', 'Converting failed', '轉檔失敗'),
  ('no_chinese_subtitles', 'No Chinese subtitles', '沒有中文字幕'),
  ('media_unreadable', 'The video file could not be read', '影片檔讀不出來'),
  ('no_peers', 'No peer sent the file list', '沒有人傳來檔案清單'),
  ('dmhy_unreachable', 'dmhy did not answer', 'dmhy 沒有回應'),
  ('collection_unreadable', 'The collection could not be read', '讀不出這個合集'),
  ('downloads_unreachable', 'The downloads folder is not reachable', '下載資料夾連不上'),
  ('download_damaged', 'The download does not match its torrent', '下載的檔案與種子不符')
ON CONFLICT (code) DO NOTHING;

INSERT INTO storage (code, label_en, label_zh_tw) VALUES
  ('media', '/media library', '/media 媒體庫'),
  ('downloads', '/downloads folder', '/downloads 下載資料夾')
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
INSERT INTO collection_state (code, label_en, label_zh_tw) VALUES
  ('reading', 'Reading', '讀取中'),
  ('analysing', 'Reading the folders', '分析資料夾'),
  ('ready', 'Waiting for you', '等你確認'),
  ('downloading', 'Downloading', '下載中'),
  ('processing', 'Processing', '處理中'),
  ('done', 'Done', '完成'),
  ('failed', 'Failed', '失敗')
ON CONFLICT (code) DO NOTHING;

INSERT INTO collection_step (code, label_en, label_zh_tw) VALUES
  ('dmhy_page', 'Reading the dmhy page', '讀取 dmhy 頁面'),
  ('peers', 'Getting the file list from peers', '向其他人取得檔案清單'),
  ('probe', 'Reading the episodes'' tracks', '讀取每集的音軌和字幕軌'),
  ('ai', 'Reading the folders', '分析資料夾')
ON CONFLICT (code) DO NOTHING;

INSERT INTO collection_file_role (code, label_en, label_zh_tw) VALUES
  ('episode', 'Episode', '正片'),
  ('subtitles', 'Subtitles', '字幕'),
  ('fonts', 'Fonts', '字型'),
  ('extra', 'Extras', '特典'),
  ('music', 'Music', '音樂'),
  ('book', 'Book', '書'),
  ('other', 'Other', '其他')
ON CONFLICT (code) DO NOTHING;

INSERT INTO collection_file_state (code, label_en, label_zh_tw) VALUES
  ('planned', 'Planned', '已規劃'),
  ('skipped', 'Not imported', '不放入'),
  ('waiting', 'Waiting to download', '等待下載'),
  ('downloading', 'Downloading', '下載中'),
  ('checking', 'Checking', '檢查中'),
  ('waiting_convert', 'Waiting to convert', '等待轉檔'),
  ('converting', 'Converting', '轉檔中'),
  ('importing', 'Into the library', '放入媒體庫'),
  ('in_library', 'In library', '已入庫'),
  ('failed', 'Failed', '失敗'),
  ('check_failed', 'Check failed', '檢查沒過')
ON CONFLICT (code) DO NOTHING;

INSERT INTO subtitle_source (code, label_en, label_zh_tw) VALUES
  ('track', 'Track inside the video', '影片內的字幕軌'),
  ('file', 'Subtitle file', '字幕檔'),
  ('burned_in', 'Already on the picture', '已燒在畫面上')
ON CONFLICT (code) DO NOTHING;

INSERT INTO subtitle_language (code, label_en, label_zh_tw) VALUES
  ('zh-Hant', 'Traditional', '繁體'),
  ('zh-Hans', 'Simplified', '簡體'),
  ('other', 'Other', '其他')
ON CONFLICT (code) DO NOTHING;

INSERT INTO subtitle_choice (code, label_en, label_zh_tw) VALUES
  ('keep', 'Keep as downloaded (no burn-in)', '照原樣放進（不燒字幕）'),
  ('track:zh-Hant', 'Burn in the Traditional track', '燒入繁體字幕軌'),
  ('track:zh-Hans', 'Burn in the Simplified track → 繁化姬', '燒入簡體字幕軌 → 繁化姬')
ON CONFLICT (code) DO NOTHING;

INSERT INTO decision_maker (code, label_en, label_zh_tw) VALUES
  ('code', 'Code', '程式判斷'),
  ('llm', 'AI', 'AI'),
  ('you', 'You', '你')
ON CONFLICT (code) DO NOTHING;

INSERT INTO media_plan (code, label_en, label_zh_tw) VALUES
  ('none', 'Straight into the library', '直接入庫'),
  ('transcode', 'H.264 only', '只轉 H.264'),
  ('burn_in', 'Burn in + H.264', '燒入字幕＋轉 H.264'),
  ('convert_burn_in', '繁化姬 → burn in + H.264', '繁化姬轉繁＋燒入＋轉 H.264'),
  ('hold', 'Waiting for you', '等你決定')
ON CONFLICT (code) DO NOTHING;

INSERT INTO convert_step (code, label_en, label_zh_tw) VALUES
  ('extract', 'Taking out the subtitles', '取出字幕'),
  ('zhconvert', 'Simplified → Traditional (繁化姬)', '簡轉繁（繁化姬）'),
  ('encode', 'Burning in + encoding H.264', '燒入字幕＋轉 H.264'),
  ('verify', 'Checking the result', '檢查結果')
ON CONFLICT (code) DO NOTHING;

INSERT INTO media_check_type (code, label_en, label_zh_tw) VALUES
  ('traditional', 'Traditional', '繁體'),
  ('sync', 'In sync', '對得上'),
  ('picture', 'Picture', '畫面')
ON CONFLICT (code) DO NOTHING;

INSERT INTO media_check_skip_reason (code, label_en, label_zh_tw) VALUES
  ('rename', 'Nothing was burned in', '沒有燒字幕'),
  ('ai_off', 'The AI helper is off', 'AI 助手已關閉')
ON CONFLICT (code) DO NOTHING;

INSERT INTO app_user_role (code, label_en, label_zh_tw) VALUES
  ('admin', 'Admin', '管理員'),
  ('user', 'User', '使用者')
ON CONFLICT (code) DO NOTHING;

INSERT INTO anime_request_state (code, label_en, label_zh_tw) VALUES
  ('waiting', 'Waiting', '等待中'),
  ('added', 'Added', '已加入'),
  ('declined', 'Declined', '已婉拒')
ON CONFLICT (code) DO NOTHING;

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
