# AutoAnime

Chinese Community focused anime auto download tool.

## Motivation
Similar project that does not fit all my needs:
- **AutoBangumi**: Mature but heavily depends on Mikan Project
  - I would like to use dhmy as main source
  - and pick my favorite sub-group
- **xarr-rss**: Exactly what I needed but
  - have premium subscription
  - author banned my ip, I cannot login, thus cannot use the app.

## Features

- **新番表 wall**: this season's shows from Bangumi, with what you track, own and still miss; one click to track.
- **RSS per season**: each season of a show has its own dmhy links, filter (`:ep:`, `:*:`) and episode offset. The release finder builds the link for you from your subgroup list.
- **Built-in downloads**: libtorrent runs inside the app. No qBittorrent, no Sonarr.
- **Per-episode control**: auto or manual per season, download one episode, skip it, or replace its release with a magnet or a `.torrent`.
- **Sonarr naming**: files land as `/media/<Title> (<Year>) [tvdb-<id>]/Season 01/<Title> - S01E05 - <Episode Title> WEBDL-1080p.mp4`, numbered by TheTVDB.
- **Optional AI check**: an OpenAI-compatible LLM is asked only when the code is unsure whether a release is the right show. It never downloads anything.
- **First-start import**: the old AutoAnime tables and (optionally) Sonarr are imported once, read only.

## Tech Stack

- **Frontend**: Vite + React (JavaScript), shadcn/ui, Tailwind
- **Backend**: Python 3.13, FastAPI, SQLAlchemy, Alembic, Procrastinate (job queues in Postgres), libtorrent
- **Database**: PostgreSQL
- **Deployment**: one Docker image (app) + Postgres

## Getting Started

1. Copy the example environment file and fill in the keys:
   ```bash
   cp .env.example .env
   ```
   Part 1 (`DATABASE_URL`, `TMDB_API_KEY`, `TVDB_API_KEY`, optional `LLM_*` and `JELLYFIN_*`) is read on every start.
   Part 2 (`MIGRATE_SONARR_*`) is read only on the first start, to import from Sonarr.
2. Start it:
   ```bash
   docker compose up --build -d
   ```
3. Open http://localhost:3000.

Volumes in `docker-compose.yml`:

| Path in the container | What it holds |
|---|---|
| `/media` | your library (the Sonarr-style show folders) |
| `/downloads` | torrents while they download and seed |
| `/data` | covers and posters as WebP under `images/` (safe to delete: they download again) |
| `./data/postgres` | the database, in the `postgres` container (never delete it) |

Upgrading an install that kept the database in the Docker volume `autoanime_postgres_data`: copy it into the empty `./data/postgres` once, before the first start, or AutoAnime starts on a blank database and My anime shows no shows. The old volume stays until you remove it.

```bash
docker compose down
docker compose run --rm --no-deps -v autoanime_postgres_data:/old:ro --entrypoint sh postgres -c 'cp -a /old/. /var/lib/postgresql/data/'
docker compose up -d
```

Port 6881 (TCP and UDP) is the torrent port. `PUID`/`PGID` set the owner of the files AutoAnime writes.

Jellyfin: with `JELLYFIN_URL` and `JELLYFIN_API_KEY` set, pick a library in Settings → Jellyfin and AutoAnime reloads it as soon as an episode lands.

Test services, each started beside the app with `docker compose -f docker-compose.yml -f <file> up -d`, their config under `./data/<service>`:

| File | Starts |
|---|---|
| `docker-compose.jellyfin.yml` | Jellyfin 10.11.8 on :8096, reading `./media` |
| `docker-compose.sonarr.yml` | Sonarr 4.0.16 on :8989, for the first-start import |

## Development

Backend (needs [uv](https://docs.astral.sh/uv/) and a Postgres):
```bash
cd backend
uv sync
uv run uvicorn app.main:app --reload --port 3000
uv run pytest -m "not network"     # offline tests
uv run pytest                      # also the live TMDB, TheTVDB, Bangumi, dmhy and LLM tests
```

Frontend (proxies `/api` to :3000):
```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
npm run lint
```

## Project Structure

```
autoanime/
├── backend/
│   ├── app/
│   │   ├── api/          # one router per screen; JSON in the shapes the screens read
│   │   ├── services/     # dmhy, TMDB, TheTVDB, Bangumi, finder, matcher, engine, library, migration
│   │   ├── queue.py      # Procrastinate queues: fetch → match → download → import, plus periodic ticks
│   │   ├── models.py     # SQLAlchemy tables
│   │   ├── seed.sql      # reference rows, preset subgroups, settings row
│   │   └── main.py       # FastAPI app; starts the worker, the engine and the first-start import
│   ├── alembic/          # schema migrations
│   └── tests/
├── frontend/src/         # pages, components, i18n (English and Traditional Chinese), api/client.js
├── Dockerfile
└── docker-compose.yml
```

## Attribution

Schedule data from [Bangumi](https://bgm.tv). Show data and posters from [TMDB](https://www.themoviedb.org); this product uses the TMDB API but is not endorsed or certified by TMDB.

[![TheTVDB](https://www.thetvdb.com/images/attribution/logo1.png)](https://thetvdb.com/subscribe)

Metadata provided by [TheTVDB](https://thetvdb.com). Please consider [adding missing information or subscribing](https://thetvdb.com/subscribe).

## License

MIT
