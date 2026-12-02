# ---- Stage 1: build the frontend ----
FROM node:24-alpine AS frontend-build

WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- Stage 2: the app (FastAPI + Procrastinate worker + libtorrent in one process) ----
FROM python:3.13-slim

# ffmpeg converts and checks episodes, 7z opens .7z and .rar subtitle archives (7zip-rar, from Debian's non-free
# section, is its RAR decoder), fontconfig lets libass find the font below
RUN sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends ffmpeg 7zip 7zip-rar fontconfig && rm -rf /var/lib/apt/lists/*
# The font every subtitle is burned in with (convert_mp4's force-font way), pinned to one commit and its checksum
ADD --checksum=sha256:34ec5dbacd7f2b8dd14569cf4a41d0eeaf2bdaede45087bf51919857a26528a2 \
    https://github.com/thomaslty/convert_mp4/raw/4a1bc934b46ce7e3e8faf15adc77e20731ebe5b0/force_fonts/GenSenRounded2-R.ttc \
    /app/fonts/GenSenRounded2-R.ttc
RUN chmod 644 /app/fonts/GenSenRounded2-R.ttc

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH \
    LOG_LEVEL=INFO

WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
# g++ only while uv builds mojimoji (cutlet's helper for romaji folder names has no Python 3.13 wheel), gone in the same layer
RUN apt-get update && apt-get install -y --no-install-recommends g++ \
    && uv sync --frozen --no-dev --no-install-project \
    && apt-get purge -y --auto-remove g++ && rm -rf /var/lib/apt/lists/*

COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY --from=frontend-build /app/frontend/dist /app/frontend/dist
COPY docker-entrypoint.sh /app/docker-entrypoint.sh
RUN chmod +x /app/docker-entrypoint.sh

EXPOSE 3000 6881 6881/udp
ENTRYPOINT ["/app/docker-entrypoint.sh"]
