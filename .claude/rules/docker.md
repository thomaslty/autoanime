---
paths:
  - "docker-compose.yml"
  - "docker-entrypoint.sh"
  - "Dockerfile"
  - "backend/app/config.py"
---

# Docker conventions

Learned by dev-convention-learner. Edit freely — your edits win.

## Volumes
- The app's own files go under `/data/<kind>/`, like `/data/images`, with `./data:/data` in `docker-compose.yml`; a new kind is a subfolder, not a new volume — seen 1, human, 2026-11-30
- Every folder the app writes (`/data`, `/downloads`, `/media`) is made and handed to `PUID:PGID` in `docker-entrypoint.sh` before `setpriv`; a path renamed in `backend/app/config.py` without that line gives the app user `PermissionError`, like `/config` → `/data` did — seen 3, code, 2026-11-30
