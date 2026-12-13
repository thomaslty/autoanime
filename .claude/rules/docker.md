---
paths:
  - "docker-compose.yml"
  - "docker-compose.*.yml"
  - "docker-entrypoint.sh"
  - "Dockerfile"
  - "backend/app/config.py"
---

# Docker conventions

Learned by dev-convention-learner. Edit freely — your edits win.

## Volumes
- Every service keeps its data in a folder under `./data`, never a Docker named volume: the app's files in `/data/<kind>/` (`./data:/data`), Postgres in `./data/postgres`, a test service's config in `./data/<service>`, like `docker-compose.yml` — seen 2, human, 2026-12-01 (was: the app's files only)
- Every folder the app writes (`/data`, `/downloads`, `/media`) is made and handed to `PUID:PGID` in `docker-entrypoint.sh` before `setpriv`; a path renamed in `backend/app/config.py` without that line gives the app user `PermissionError`, like `/config` → `/data` did, and `/data/log` — seen 4, code, 2026-12-01
- Local runs use the root `./media`, `./downloads` and `./data`, never copies under `dev/`, like `docker-compose.yml`'s three bind mounts — seen 1, human, 2026-12-01

## Logs
- The image logs at INFO (`ENV LOG_LEVEL=INFO` in `Dockerfile`) and this repo's compose at DEBUG (`LOG_LEVEL=${LOG_LEVEL:-DEBUG}`), so local runs are DEBUG and a deploy of the image is INFO, like `docker-compose.yml` — seen 1, human, 2026-12-01

## Test services
- An outside app the tests need (Jellyfin, Sonarr) gets its own add-on file at the root, `docker-compose.<service>.yml`, committed and started with `docker compose -f docker-compose.yml -f docker-compose.<service>.yml up -d`; keys come from the shell or `.env`, never the file, like `docker-compose.jellyfin.yml` and `docker-compose.authentik.yml` (with its `authentik-blueprint.yaml`) — seen 2, human, 2026-12-13
