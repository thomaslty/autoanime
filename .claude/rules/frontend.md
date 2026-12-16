---
paths:
  - "frontend/**"
---

# Frontend conventions

Learned by dev-convention-learner. Edit freely — your edits win.

## Screens
- Every code a reference table holds that the UI shows (like `torrent_state` in `backend/app/seed.sql`) has a label in both languages in `frontend/src/i18n/messages.js` and a place in the screen's state lists, like `queued` in `frontend/src/pages/DownloadsPage.jsx` `GROUPS` — seen 2, code, 2026-11-30
- Every `{placeholder}` in a message is filled by the API payload it is used with, like `found` in `queue.task.match_season` from the job target in `backend/app/api/downloads.py` `_target`, and `title` in `queue.task.read_collection` (`#<id>` once the collection is removed) — seen 3, code, 2026-12-01
- TheTVDB's credit stays on every screen (their licence terms): `<TvdbAttribution short />` in the sidebar footer of `frontend/src/components/Layout.jsx`, and the full one under the Schedule wall and in Settings — seen 3, human, 2026-11-30
- A choice made per episode, like its subtitles, is a dropdown in its own column of the episodes table, like the per-file picker in the Backfill window, never a tick in the … menu; an episode you did not change shows `Season · <pick>` and follows the season card, like `EpisodeSubtitle` in `frontend/src/pages/AnimeDetailPage.jsx` — seen 1, human, 2026-12-06
- A value set in `.env` shows read-only in Settings, its row hinted with `settings.envVar` and the variable's name and a key shown as dots, never an input, like the Jellyfin and LLM rows in `frontend/src/pages/SettingsPage.jsx`, and the font and 繁化姬 rows of the Media card — seen 8, code, 2026-12-01
- Every task Job queues lists has `queue.task.<task name>` in both languages, like `reload_jellyfin` in `frontend/src/i18n/messages.js`, and `check_media`, `convert_episode`, `read_collection` — seen 6, code, 2026-12-01
- The collection page is layout A only (`components/collection/VariantTable.jsx`); the mockup's other layouts and its layout switch are not built, like `frontend/src/pages/CollectionPage.jsx` — seen 1, human, 2026-12-01
- A screen built from an approved full mockup in `mockup/<slug>/` copies its component byte for byte: only the `@/api/mock` import becomes `@/api/client` and the calls' arguments change; anything the real app needs goes in the page around it, like `frontend/src/components/anime/BackfillDialog.jsx` and `RecognizeSubgroupDialog.jsx`, and their snapshots in `AnimeDetailPage.jsx`, and `SignInPage.jsx` / `RequestsPage.jsx` — seen 3, human, 2026-12-13
- A page a `user` may open (Schedule, Search, Requests, Settings) sits outside `AdminRoute` in `frontend/src/App.jsx`, every other page inside it; on a shared page an admin-only button shows only when `useAuth().isAdmin`, like Sync and the tile click in `SchedulePage.jsx` — seen 1, human, 2026-12-13
- Backfill opens only from the show page, on the season tab you are on ("Backfill season N"), never from Schedule or Search, like `frontend/src/pages/AnimeDetailPage.jsx` — seen 1, human, 2026-12-06
- Switching what a screen lists, like the Schedule's season, shows skeleton boxes (`GridSkeleton`) until the new list arrives, never the old list, like `frontend/src/pages/SchedulePage.jsx` — seen 1, human, 2026-12-15

## Layout
- A card in a shadcn grid (`RadioGroup`, lists) that holds a `truncate` line gets `min-w-0` on the card itself, or the grid column grows to the full title and pushes badges off screen, like `CandidateCard` in `frontend/src/components/anime/ReleaseFinder.jsx` — seen 1, code, 2026-11-30

## Testing
- A spec runs against the real app and makes a state it can't reach on demand (an unreachable `/media`, a burned-in group, the moment a season is loading) with `page.route` on that one endpoint, answered or held, never a mock in the app code, like `frontend/test/schedule-season-switch.spec.js` and `media-status.spec.js` — seen 3, code, 2026-12-16
