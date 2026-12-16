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
# section, is its RAR decoder), fontconfig lets libass find the font below. ffmpeg never loads libLLVM, libgallium or
# libz3 (196 MB that only draw 3D on a graphics card): their files go, and ldd stops the build if ffmpeg or ffprobe
# ever needs one of them
RUN sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends ffmpeg 7zip 7zip-rar fontconfig \
    && rm -f /usr/lib/x86_64-linux-gnu/libLLVM.so.* /usr/lib/x86_64-linux-gnu/libgallium-*.so /usr/lib/x86_64-linux-gnu/libz3.so.* \
    && ! ldd /usr/bin/ffmpeg /usr/bin/ffprobe | grep 'not found' \
    && mkdir -p /app/fonts \
    && rm -rf /var/lib/apt/lists/*
# The font every subtitle is burned in with (convert_mp4's force-font way), pinned to one commit and its checksum.
# /app/fonts is made in the step above: ADD --chmod would give the folders it makes the file's 644, and the app user
# could not enter /app
ADD --chmod=644 --checksum=sha256:34ec5dbacd7f2b8dd14569cf4a41d0eeaf2bdaede45087bf51919857a26528a2 \
    https://github.com/thomaslty/convert_mp4/raw/4a1bc934b46ce7e3e8faf15adc77e20731ebe5b0/force_fonts/GenSenRounded2-R.ttc \
    /app/fonts/GenSenRounded2-R.ttc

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
# uv is mounted for this step only and keeps no cache, so neither is in the image; g++ only while uv builds mojimoji
# (cutlet's helper for romaji folder names has no Python 3.13 wheel), gone in the same layer
RUN --mount=from=ghcr.io/astral-sh/uv:0.13.10,source=/uv,target=/usr/local/bin/uv \
    apt-get update && apt-get install -y --no-install-recommends g++ \
    && uv sync --frozen --no-dev --no-install-project --no-cache \
    && apt-get purge -y --auto-remove g++ && rm -rf /var/lib/apt/lists/*

COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY --from=frontend-build /app/frontend/dist /app/frontend/dist
COPY docker-entrypoint.sh /app/docker-entrypoint.sh
RUN chmod +x /app/docker-entrypoint.sh

EXPOSE 3000 6881 6881/udp
ENTRYPOINT ["/app/docker-entrypoint.sh"]
