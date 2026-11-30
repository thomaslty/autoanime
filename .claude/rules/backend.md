---
paths:
  - "backend/**"
---

# Backend conventions

Learned by dev-convention-learner. Edit freely — your edits win.

## Library and files
- Library folders and file names follow Sonarr's standard format exactly: `<Title> (<Year>) [tvdb-<id>]/Season 01/<Title> - S01E05 - <Episode Title> <Quality>.<ext>`, with the episode title shortened with `...` when the name would pass 255 bytes, like `backend/app/services/library.py` — seen 3, human, 2026-11-30
- Before anything writes to or judges files in `/media`, check `library_offline(session)` or `root_reachable(expect_files=True)`: an empty `/media` while the database lists files is an unmounted share, so nothing is copied, deleted or marked removed, like `backend/app/queue.py` `import_episode` and `reconcile_library` — seen 9, code, 2026-11-30
- A pasted magnet or uploaded `.torrent` is read by libtorrent (`lt.parse_magnet_uri`, `lt.torrent_info`) before the old release or file is touched; a refusal answers `invalid_magnet` / `invalid_torrent`, like `backend/app/api/library.py` `set_episode_release` — seen 2, code, 2026-11-30

## Async and threads
- Blocking work (file copies, Alembic, stopping the engine) runs through `await asyncio.to_thread(...)`, never on the event loop that serves the API and the worker heartbeat, like `backend/app/queue.py` `import_episode` and `backend/app/main.py` — seen 3, code, 2026-11-30
- Engine callbacks run on libtorrent's thread and reach the database only through `_run(...)` onto the event loop; keep the future when the write must finish before shutdown, like `backend/app/services/downloads.py` `on_resume_data` — seen 5, code, 2026-11-30
- After an `await` that lets API requests run (a thread copy, a network call), reload the row and check it did not change before writing a result onto it, like the release check after the copy in `backend/app/queue.py` `import_episode` — seen 1, code, 2026-11-30

## Errors
- An error code stored on a row (episode, torrent, link) gets an `error_reason` row in `backend/app/seed.sql` with English and 繁體 labels, and every code the API sends gets `errors.<code>` in both languages in `frontend/src/i18n/messages.js`, like `library_unreachable` — seen 3, code, 2026-11-30

## Testing
- A bug fix starts with a failing test named as the behaviour in plain English, like `test_a_long_episode_title_is_shortened_so_the_file_name_fits_255_bytes` in `backend/tests/test_library.py` — seen 12, code, 2026-11-30
