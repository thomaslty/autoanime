---
paths:
  - "backend/**"
---

# Backend conventions

Learned by dev-convention-learner. Edit freely — your edits win.

## Library and files
- Library folders and file names follow Sonarr's standard format exactly: `<Title> (<Year>) [tvdb-<id>]/Season 01/<Title> - S01E05 - <Episode Title> <Quality>.<ext>`, with the episode title shortened with `...` when the name would pass 255 bytes, like `backend/app/services/library.py` — seen 3, human, 2026-11-30
- A show folder's name is always English or romaji, never Japanese: TheTVDB's then TMDB's English name, the original title when it is in Latin letters, an other name in Latin letters, and last romaji made from the Japanese title by cutlet, all through `library.folder_title`, like `catalog.ensure_anime` and the search's `tvdbName` — seen 1, human, 2026-12-02
- Before anything writes to or judges files in `/media`, check `library_offline(session)` or `root_reachable(expect_files=True)`: an empty `/media` while the database lists files is an unmounted share, so nothing is copied, deleted or marked removed, like `backend/app/queue.py` `import_episode`, `reconcile_library` and `catalog.rename_tba_files` — seen 10, code, 2026-11-30
- A pasted magnet or uploaded `.torrent` is read by libtorrent (`lt.parse_magnet_uri`, `lt.torrent_info`) before the old release or file is touched; a refusal answers `invalid_magnet` / `invalid_torrent`, like `backend/app/api/library.py` `set_episode_release` — seen 2, code, 2026-11-30

## Collections
- An episode a collection brings is linked only through `collection_file.anime_episode_id` (`anime_episode.anime_season_release_id` is UNIQUE and stays NULL): read its release with `pipeline.release_id_of` and its file with `collections.file_of_episode`, and unlink it when it gets another release, like `_replace_release` in `backend/app/api/library.py` — seen 4, code, 2026-12-01

## Subtitles
- Traditional or Simplified is judged on the lines that start in the middle half of the episode (`media.language_of_lines`, 25–75 % of its length), never on its start: a lazy group sings the opening in Simplified and subtitles the episode in Traditional; a collection's Read downloads the start and 16 MB from the middle of each file for this (`collections.read_plan`), like `checks.traditional` and `pipeline._tracks` — seen 1, human, 2026-12-01
- A subtitle archive (.zip, .7z, .rar) is opened only through `media.extract_archive`: 7z by the type its first bytes show (`-t7z`, `-trar`, `-trar5`), listed and extracted with the same switches (subtitle names only, no alternate streams), and refused when its entries' bytes plus 4 KB per path level pass the cap, like `test_a_hidden_stream_in_a_rar_is_never_written` — seen 1, human, 2026-12-01

## Logging
- Each module logs through `logging.getLogger(__name__)` into `./data/log/<date>.log`: DEBUG for each command, prompt and answer (cut to 2,000 characters), INFO for each step done, WARNING for a retry or a fallback, ERROR for a give-up, and never a key's value, like `backend/app/services/convert.py` — seen 9, human, 2026-12-01

## Outside data and images
- Covers and posters never reach the browser as their site's URL: the API sends `/api/images/…` (`images.poster_src`, `images.cover_src`) and the app saves each one once as WebP under `/data/images`, like `backend/app/services/images.py` — seen 1, human, 2026-11-30
- The Schedule's covers are Bangumi's large cover through its 400 px resizer (`/r/400/pic/<cover_path>`), never the 150 px `common` one, like `_cover_path` in `backend/app/services/bangumi.py` — seen 1, human, 2026-11-30
- What a screen or job reads from an outside site (the Schedule list, show details, other names) is stored in the database, not kept in memory or a file cache, like `bangumi_subject` read by `entries_for` in `backend/app/api/schedule.py` — seen 2, human, 2026-11-30
- Stored outside data has a fetched time and is fetched again on a schedule: a show every 12 h until it ends, a running Bangumi season every 6 h, a past one once; a blank from the site never erases ours and a value you set (`name_zh_set_by_user`) is kept, like `catalog.refresh_anime` — seen 2, human, 2026-11-30
- A call AutoAnime makes to another app on its own events, like the Jellyfin reload, starts at once on the first event; later events join one waiting job (`queueing_lock`) that goes when the other app is idle and a gap has passed, never a fixed wait before the first call, like `reload_jellyfin` in `backend/app/queue.py` — seen 1, human, 2026-12-01

## Settings
- A `.env` setting that tunes behaviour has a default in `backend/app/config.py` and sits commented out with that default in `.env.example`, so nobody has to set it, like `JELLYFIN_RELOAD_GAP_SECONDS`, and `LOG_LEVEL`, `ZHCONVERT_URL`, `FONT_NAME` — seen 2, human, 2026-12-01

## Async and threads
- Blocking work (file copies, Alembic, stopping the engine) runs through `await asyncio.to_thread(...)`, never on the event loop that serves the API and the worker heartbeat, like `backend/app/queue.py` `import_episode`, `backend/app/main.py` and the WebP save in `backend/app/services/images.py`, and the ffmpeg runs of `collections.probe_files` — seen 6, code, 2026-12-01
- Engine callbacks run on libtorrent's thread and reach the database only through `_run(...)` onto the event loop; keep the future when the write must finish before shutdown, like `backend/app/services/downloads.py` `on_resume_data` — seen 5, code, 2026-11-30
- After an `await` that lets API requests run (a thread copy, a network call), reload the row and check it did not change before writing a result onto it, like the release check after the copy in `backend/app/queue.py` `import_episode` and `session.refresh(anime)` after the TMDB call in `refresh_due_shows` — seen 3, code, 2026-11-30

## Errors
- An error code stored on a row (episode, torrent, link) gets an `error_reason` row in `backend/app/seed.sql` with English and 繁體 labels, and every code the API sends gets `errors.<code>` in both languages in `frontend/src/i18n/messages.js`, like `library_unreachable`, and `media_unreadable` — seen 4, code, 2026-12-01

## Testing
- An outside app a test talks to is a real HTTP server on 127.0.0.1 (`ThreadingHTTPServer`) that records the calls it got and can answer an error, never a mock of httpx; one that several test files use sits in `backend/tests/<app>_server.py`, like `jellyfin_server.py`, and `zhconvert_server.py`, `llm_server.py` — seen 6, code, 2026-12-01
- A bug fix starts with a failing test named as the behaviour in plain English, like `test_a_long_episode_title_is_shortened_so_the_file_name_fits_255_bytes` in `backend/tests/test_library.py`, and `test_a_japanese_track_is_not_read_as_chinese` in `backend/tests/test_media.py` — seen 25, code, 2026-12-01
- Media tests use real files made by ffmpeg (`tests/media_helpers.py`) and real torrents from a libtorrent seeder (`tests/torrent_helpers.Seeder`), never a mocked probe or engine, like `backend/tests/test_scenarios.py` — seen 9, code, 2026-12-01
- A change to how subtitles are found, converted or checked keeps `backend/tests/test_scenarios.py` passing: the user's three cases (a track in the mkv, an .ass in a zip or next to the video, a title saying Traditional), each Traditional and Simplified through 繁化姬, and a Traditional track whose opening is Simplified (1d) — seen 2, human, 2026-12-01
- The production first start imports from Sonarr alone (the old AutoAnime is dropped), so a change to `backend/app/services/migration.py` is also run on an empty database against a real Sonarr, not only the fake in `backend/tests/test_migration.py`, like `docker-compose.sonarr.yml` — seen 1, human, 2026-12-01
