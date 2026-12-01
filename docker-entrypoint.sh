#!/bin/sh
set -e

PUID=${PUID:-1000}
PGID=${PGID:-1000}

# Only the top folders: /media and /downloads can be large network shares.
mkdir -p /data /data/log /downloads /media
chown "$PUID:$PGID" /data /data/log /downloads /media 2>/dev/null || true

echo "Starting AutoAnime as UID $PUID, GID $PGID"
cd /app/backend
exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups \
  uvicorn app.main:app --host 0.0.0.0 --port 3000 --proxy-headers
