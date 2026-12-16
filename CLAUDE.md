# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

AutoAnime is a Chinese community-focused anime auto-downloader. It finds releases on dmhy through RSS links set per anime season, downloads them with a built-in libtorrent engine, and copies them into the library with Sonarr's folder and file names. No Sonarr or qBittorrent is needed; Sonarr is read once, on the first start, to import shows.

## Commands

### Backend (Python 3.13, uv)
```bash
cd backend
uv sync                                          # install
uv run uvicorn app.main:app --reload --port 3000 # run (needs DATABASE_URL)
uv run alembic revision --autogenerate -m "..."  # new schema migration after editing app/models.py
uv run alembic upgrade head                      # apply (the app also runs this on start)
```

### Backend tests (pytest)
```bash
cd backend
uv run pytest -m "not network"          # offline suite
uv run pytest                           # plus live TMDB, TheTVDB, Bangumi, dmhy and LLM tests (keys in ../.env)
uv run pytest tests/test_api.py -k magnet
```
Tests create a throwaway database per run on the local Postgres container `autoanime-dev-postgres` (127.0.0.1:55432; override with `TEST_ADMIN_DATABASE_URL`).

### Frontend
```bash
cd frontend
npm run dev          # Dev server at http://localhost:5173, proxies /api to :3000
npm run build        # Production build (served by FastAPI from frontend/dist)
npm run lint         # ESLint
```

### Frontend tests (Playwright)
```bash
cd frontend
npx playwright test                    # specs in frontend/test/, against http://localhost:3000
```

### Docker
```bash
docker compose down && docker compose up --build -d   # Rebuild and test (standard dev procedure)
```
Volumes: `./media:/media` (the library), `./downloads:/downloads` (torrents), `./data:/data` (`images/`: covers and posters as WebP, safe to delete — they download again), `./data/postgres` (the database; no Docker volumes).
Test services: `docker compose -f docker-compose.yml -f docker-compose.jellyfin.yml up -d` (Jellyfin 10.11.8, :8096) or `-f docker-compose.sonarr.yml` (Sonarr 4.0.16, :8989); their keys come from the shell or `.env`.

### Add shadcn components
```bash
cd frontend && npx shadcn@latest add <component-name>
```

## Tech Stack Constraints

| Category | Requirement |
|----------|-------------|
| Backend | Python 3.13 (libtorrent wheels stop at 3.13), FastAPI, SQLAlchemy async, Alembic, Procrastinate, Pillow (WebP covers) |
| Frontend language | JavaScript only (no TypeScript) |
| UI Components | shadcn/ui only |
| Icons | Lucide React |
| CSS | Tailwind CSS (component-scoped, never modify `index.css`) |

- Minimize new package installations — ask user before adding any
- Keys (TMDB, TheTVDB, LLM) live in the repo-root `.env`; never print or commit them
- Library docs: use the `context7` tools

## Architecture

### Backend (`backend/app/`)

- `api/` — one router per screen (`library.py`, `schedule.py`, `downloads.py`, `settings.py`, `system.py`), plus `images.py` (`GET /api/images/{bangumi|tmdb}/…`: covers and posters from `/data/images`); `shapes.py` builds the JSON the screens read (camelCase). Errors are `{code, detail}` via `ApiError`.
- `services/` — `dmhy` (RSS fetch and parse), `titles` (release title parsing, the `:ep:` filter), `tmdb`, `tvdb`, `bangumi`, `images` (download a cover or poster once, keep it as WebP), `jellyfin` (library list, test, one-library reload), `catalog` (shows and episodes; `refresh_anime` brings one up to date; `look_for_files` links what is already in `/media`, before anything downloads), `folders` (Unmatched folders: which show a folder is, by code, then the AI, then you), `finder` (builds a season's RSS link from your subgroup list), `matcher` (releases → the one chosen release per episode), `engine` (libtorrent in a thread), `downloads` (engine ↔ database), `library` (Sonarr naming, copy into `/media`), `migration` (first-start import), `llm` (optional checker).
- `queue.py` — Procrastinate queues, jobs stored in Postgres:

| Queue / task | Does |
|---|---|
| fetch · `fetch_feed(link_id)` | one RSS link → `anime_season_release` rows |
| match · `match_season(season_id)` | releases → one chosen release per episode |
| download · `download_episode(episode_id)` | the chosen release → a torrent in the engine |
| import · `import_episode(torrent_id)` | the finished file → `/media`, Sonarr name |
| `tick_feeds` (1 min), `tick_aired` (10 min), `tick_seeding` (1 min) | periodic |
| `tick_library` (15 min) | reads `/media`: files you added, renamed or deleted, and folders no show has |
| `tick_bangumi_data` (15 min) | once a day: every bangumi-data show with its TMDB id, so a Schedule tile is tied to a show you have |
| import · `reload_jellyfin` | the picked Jellyfin library, at once after an import; later imports join one waiting job, sent when Jellyfin is idle and `JELLYFIN_RELOAD_GAP_SECONDS` (30) passed |
| `tick_metadata` (1 h) | ≤ 20 shows not ended and fetched over 12 h ago: titles, dates, names again; a `TBA` file the app named gets its title |

- `main.py` — lifespan: Alembic upgrade + `seed.sql`, first-start migration, engine, worker; serves `frontend/dist`.
- `events.py` — Server-Sent Events on `GET /api/events`: `episode.updated`, `torrent.updated`, `torrent.removed`, `season.updated`, `job.updated`, `migration.updated`, `settings.updated`, `subgroup.learned`.

### Frontend (`frontend/src/`)

React SPA with React Router (`App.jsx`): `pages/` (Schedule wall, My anime, detail, Search, Backfill, Unmatched folders, Downloads, Job queues, Settings), `components/anime/` (release finder, episode dialogs), `i18n/` (English UI by default, Traditional Chinese titles), `api/client.js` (every backend call, plus `subscribeEvents`).

### Database (PostgreSQL)

Schema: `backend/app/models.py`; migrations in `backend/alembic/versions/`; reference rows in `backend/app/seed.sql`. Design and column notes: `plan/autoanime-revamp/design.md` (local).

Core tables: `anime`, `anime_season`, `anime_episode`, `anime_episode_event`, `anime_season_link`, `anime_season_release`, `torrent`, `subgroup`, `app_setting` (one row; `jellyfin_library_id` is the library to reload), `data_migration_step`, `anime_alias` (other names, for the finder), `bangumi_season` / `bangumi_subject` / `bangumi_season_subject` (the Schedule page's lists, fetched again after 6 h while a season runs), plus reference tables (`*_state`, `*_source`, `error_reason`, ...).

> ⚠️ **Never write migration files by hand**: edit `models.py`, then `uv run alembic revision --autogenerate`, and check the result.

## Custom filter syntax

A season link's filter (`titles.filter_to_regex`):
- `:ep:` — the episode number (**mandatory**)
- `:*:` — any text
- everything else is literal; spaces collapse; a leading `[搬運]` repost tag is always allowed

Offset: `episode = rssEpisode - offset` (a group that numbers season 2 from 29 has offset 28).

## Dev Procedure

After finishing coding, rebuild and test with Docker:
```bash
docker compose down && docker compose up --build -d
```

## Visual Verification & Screenshots

Any UI/visual change must be visually confirmed before being marked complete. Type checks and tests prove code correctness, not feature correctness.

- **Use Playwright in headless mode** to drive the app and exercise the changed flow.
- **Take a screenshot for every meaningful action** (navigation, hover, dialog open, drag, etc.) and confirm the expected visual state in each.
- **Save screenshots under `frontend/test/screenshots/`** — this directory is gitignored and must stay that way (do not commit screenshot output).
- **Both bug fixes and new features require visual confirmation** — claiming "fixed" or "done" without a screenshot of the working state is not acceptable.
- **If Claude cannot visually confirm** a screenshot (e.g. tooltip rendering quirks, asynchronous reflow timing), **ask the user to verify manually** before marking the task done.

## Access Points

- App (Docker): http://localhost:3000 (FastAPI serves the frontend and `/api`)
- Frontend dev server: http://localhost:5173
- Health check: http://localhost:3000/api/health
- System status: http://localhost:3000/api/system/status
