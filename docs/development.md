# Development

## Tech stack

- **Frontend**: Vite + React (JavaScript), shadcn/ui, Tailwind
- **Backend**: Python 3.13, FastAPI, SQLAlchemy, Alembic, Procrastinate (job queues in Postgres), libtorrent
- **Media**: ffmpeg (check, burn in, encode), 7z (subtitle archives)
- **Database**: PostgreSQL
- **Deployment**: one Docker image (app) + Postgres

## Run it from source

Backend (needs [uv](https://docs.astral.sh/uv/), a Postgres, ffmpeg and 7z):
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

## Test services

Each starts beside the app with `docker compose -f docker-compose.yml -f <file> up -d`, its config under `./data/<service>`:

| File | Starts |
|---|---|
| `docker-compose.jellyfin.yml` | Jellyfin 10.11.8 on :8096, reading `./media` |
| `docker-compose.sonarr.yml` | Sonarr 4.0.16 on :8989, for the first-start import |

## Project structure

```
autoanime/
├── backend/
│   ├── app/
│   │   ├── api/          # one router per screen; JSON in the shapes the screens read
│   │   ├── services/     # dmhy, TMDB, TheTVDB, Bangumi, finder, matcher, engine, library, media, convert, collections, migration
│   │   ├── queue.py      # Procrastinate queues: fetch → match → download → check → convert → import, plus periodic ticks
│   │   ├── models.py     # SQLAlchemy tables
│   │   ├── seed.sql      # reference rows, preset subgroups, settings row
│   │   └── main.py       # FastAPI app; starts the worker, the engine and the first-start import
│   ├── alembic/          # schema migrations
│   └── tests/
├── frontend/src/         # pages, components, i18n (English and Traditional Chinese), api/client.js
├── docs/                 # this page, storage, the README's pictures
├── Dockerfile
└── docker-compose.yml
```
