---
paths:
  - "backend/app/services/**"
  - "backend/app/api/**"
  - "backend/app/queue.py"
  - "backend/tests/**"
---

# Backend conventions: library and files

Learned by dev-convention-learner. Edit freely — your edits win.

## Library and files
- Library folders and file names follow Sonarr's standard format exactly: `<Title> (<Year>) [tvdb-<id>]/Season 01/<Title> - S01E05 - <Episode Title> <Quality>.<ext>`, with the episode title shortened with `...` when the name would pass 255 bytes, like `backend/app/services/library.py` — seen 3, human, 2026-11-30
- A show folder's name is always English or romaji, never Japanese: TheTVDB's then TMDB's English name, the original title when it is in Latin letters, an other name in Latin letters, and last romaji made from the Japanese title by cutlet, all through `library.folder_title`, like `catalog.ensure_anime` and the search's `tvdbName` — seen 1, human, 2026-12-02
- Before anything writes to or judges files in `/media` or `/downloads`, ask `storage.probe_media(session)` / `storage.probe(code)` (`library_offline` wraps it): it looks in a thread with a 10 s limit, and an empty `/media` while the database lists files is an unmounted share. A lost share is kept in `storage_outage` (`storage.report`, `storage.lost`) and the job raises `StorageUnreachable` to wait (`SHARE_RETRY`), never marking anything Failed or Removed, like `import_episode` and `reconcile_library` in `backend/app/queue.py` — seen 11, code, 2026-12-06 (was: `root_reachable` on the event loop)
- What is written to the NAS is trusted only after it is read back from the share with its cached pages dropped (`posix_fadvise(DONTNEED)`), never by its size: a copy into `/media` by sha256 before it gets the episode's name, a finished download by each piece's SHA-1, like `library.copy_in` and `Engine.bad_pieces` — seen 2, code, 2026-12-06
- A pasted magnet or uploaded `.torrent` is read by libtorrent (`lt.parse_magnet_uri`, `lt.torrent_info`) before the old release or file is touched; a refusal answers `invalid_magnet` / `invalid_torrent`, like `backend/app/api/library.py` `set_episode_release` — seen 2, code, 2026-11-30
- A folder in `/media` that no show has is never added by itself: it waits on its own page (Unmatched folders) until you match it to a show, and its files are only read, never renamed or moved, like `backend/app/services/folders.py` — seen 2, human, 2026-12-16
- Before anything chooses or queues a download it looks for the episode's file in `/media` (`catalog.look_for_files`) and downloads nothing while `/media` is away, like `matcher.choose_releases`, the switch to auto in `backend/app/api/library.py`, and `add` and `start` in `backend/app/services/collections.py` — seen 4, human, 2026-12-16
- A folder is a show by the id in its name (`library.folder_id`), then by its exact name, and a show with another TheTVDB id than the folder's is never offered for it, like `catalog.folder_of` and `folders._search` — seen 2, human, 2026-12-16
