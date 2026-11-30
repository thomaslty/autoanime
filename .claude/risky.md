## Claude only
- `backend/alembic/versions/` — runs on the server's only database the first time the new image starts
- `backend/app/services/migration.py` — renames the old tables to `legacy_*` and imports 242 series in one transaction
## Deep pass
- `backend/app/services/library.py` — deletes library files and must read a missing `/media` root as "unknown", never as "gone"
- `backend/app/services/matcher.py` — keeps one chosen release per episode and never re-downloads an episode that has one
- `backend/app/services/engine.py` — removes torrents and deletes the `/downloads` copy when seeding ends
- `backend/app/api/episodes.py` — magnet paste and delete-file routes, reachable by anyone on the LAN (no login)
## Patterns
- `remove_torrent(`
- `delete_files`
- `unlink(`
- `os.remove(`
- `shutil.rmtree(`
- `DROP TABLE`
- `ALTER TABLE`
- `RENAME TO`
