---
paths:
  - "backend/app/services/**"
  - "backend/app/api/**"
  - "backend/app/queue.py"
  - "backend/tests/**"
---

# Backend conventions: outside data

Learned by dev-convention-learner. Edit freely — your edits win.

## Stored, refetched
- Covers and posters never reach the browser as their site's URL: the API sends `/api/images/…` (`images.poster_src`, `images.cover_src`, `images.acgsecrets_cover_src`) and the app saves each one once as WebP under `/data/images`, like `backend/app/services/images.py` — seen 2, human, 2026-12-06
- The Schedule's covers are Bangumi's large cover through its 400 px resizer (`/r/400/pic/<cover_path>`), never the 150 px `common` one, like `_cover_path` in `backend/app/services/bangumi.py` — seen 1, human, 2026-11-30
- What a screen or job reads from an outside site (the Schedule list, show details, other names) is stored in the database, not kept in memory or a file cache, like the four sites' tables read by `schedule.wall` in `backend/app/services/schedule.py` — seen 3, human, 2026-12-06
- Stored outside data has a fetched time and is fetched again on a schedule: a show every 12 h until it ends, a running season every 6 h (each site's own season row, `schedule.fresh`), a past one once; a blank from the site never erases ours and a value you set (`name_zh_set_by_user`) is kept, like `catalog.refresh_anime` — seen 3, human, 2026-12-06
- A call AutoAnime makes to another app on its own events, like the Jellyfin reload, starts at once on the first event; later events join one waiting job (`queueing_lock`) that goes when the other app is idle and a gap has passed, never a fixed wait before the first call, like `reload_jellyfin` in `backend/app/queue.py` — seen 1, human, 2026-12-01

## Several sites for one thing
- Each outside site keeps its own set of tables (season, show, order) and a sync writes only the tables of the site that answered, so one site never overwrites another's rows, like `bangumi_data_*`, `acgsecrets_*` and `syoboi_*` beside bgm.tv's `bangumi_*` in `backend/app/models.py` — seen 1, human, 2026-12-06
- A screen mixes the sites when it reads: each field from the highest site in the order (bgm.tv, bangumi-data, acgsecrets, syoboi) that has it, so a higher site that comes back wins again the next time the page loads, like `_mix` in `backend/app/services/schedule.py` — seen 1, human, 2026-12-06
- Sync by the list stops at the first site that answers; a site picked by hand syncs only that site, like `schedule.sync_season` — seen 1, human, 2026-12-06
- One site's copy of another site's id (the Bangumi id) has no foreign key, because the other site may not have that row yet, like `acgsecrets_anime.bangumi_subject_id` and `anime_tvdb_season.bangumi_subject_id` (migration 0007; was `anime_season`'s, migration 0006) — seen 6, code, 2026-12-06
