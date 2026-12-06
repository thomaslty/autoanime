<div align="center">
<img src="docs/logo.png" alt="AutoAnime" width="112">

# AutoAnime

[![release](https://img.shields.io/github/v/release/thomaslty/autoanime)](https://github.com/thomaslty/autoanime/releases) [![image](https://img.shields.io/badge/image-ghcr.io-2496ED?logo=docker&logoColor=white)](https://github.com/thomaslty/autoanime/pkgs/container/autoanime) [![build](https://img.shields.io/github/actions/workflow/status/thomaslty/autoanime/release.yml?label=build)](https://github.com/thomaslty/autoanime/actions/workflows/release.yml) [![stars](https://img.shields.io/github/stars/thomaslty/autoanime)](https://github.com/thomaslty/autoanime/stargazers)

**Track this season's anime from a 新番表, and every episode comes from dmhy into your library with Traditional Chinese subtitles.**
</div>

> AutoAnime is a downloader for your own library, not a media server or a torrent site. It only fetches from the dmhy links you give a season — it never replaces a file you already have.

<div align="center"><img src="docs/screenshots/schedule.webp" alt="The 新番表: this season's shows by weekday, with what you track" width="860"></div>

## Contents

- [Features](#features)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Screens](#screens)
- [Motivation](#motivation)
- [Attribution](#attribution)

## Features

- **The whole season on one page**: the 新番表 shows every show airing this season with what you track, own and still miss, and one click tracks a show, named in 繁體中文.
- **Releases from the subgroups you trust**: each season follows your own dmhy links, ranked by your subgroup list, and you can still pick, skip or replace any single episode.
- **Traditional Chinese that plays everywhere**: Simplified subtitles become Traditional and go onto the picture of a file every TV and phone plays; an episode that fails the check waits for you instead of landing broken.
- **One app instead of three**: no qBittorrent or Sonarr to keep running; files land in Sonarr's folder names, and Jellyfin reloads as soon as an episode arrives.
- **Your library stays yours**: the first start brings in your Sonarr shows without touching Sonarr, a file you already have is never replaced, and Backfill fills an old season from one season pack.

## Quick start

### Docker Compose

1. Save this as `docker-compose.yml`:
   ```yaml
   services:
     autoanime:
       image: ghcr.io/thomaslty/autoanime:latest
       container_name: autoanime
       env_file: .env
       ports:
         - "3000:3000"
         - "6881:6881"
         - "6881:6881/udp"
       volumes:
         - ./media:/media
         - ./downloads:/downloads
         - ./data:/data
       depends_on:
         postgres:
           condition: service_healthy
       restart: unless-stopped

     postgres:
       image: postgres:16-alpine
       container_name: autoanime-postgres
       environment:
         - POSTGRES_USER=autoanime
         - POSTGRES_PASSWORD=autoanime
         - POSTGRES_DB=autoanime
       volumes:
         - ./data/postgres:/var/lib/postgresql/data
       healthcheck:
         test: ["CMD-SHELL", "pg_isready -U autoanime"]
         interval: 5s
         timeout: 5s
         retries: 5
       restart: unless-stopped
   ```
2. Get the settings file, and fill in `TMDB_API_KEY` and `TVDB_API_KEY`:
   ```bash
   curl -o .env https://raw.githubusercontent.com/thomaslty/autoanime/master/.env.example
   ```
3. Start it, then open http://localhost:3000:
   ```bash
   docker compose up -d
   ```

### Build from source

```bash
git clone https://github.com/thomaslty/autoanime.git && cd autoanime
cp .env.example .env              # fill in TMDB_API_KEY and TVDB_API_KEY
docker compose up --build -d      # http://localhost:3000
```

### Without Docker

Python 3.13, Node, Postgres, ffmpeg and 7z: see [docs/development.md](docs/development.md).

## Configuration

Nothing is required to start; the TMDB and TheTVDB keys are needed to add shows.

| Variable | Required | Default | What it does |
|---|---|---|---|
| `TMDB_API_KEY` | to add shows | — | Chinese names, posters and search, from [TMDB](https://www.themoviedb.org/settings/api) |
| `TVDB_API_KEY` | to add shows | — | season and episode numbers and air dates, from [TheTVDB](https://thetvdb.com/api-information) |
| `TVDB_PIN` | for a subscriber key | — | your TheTVDB subscriber PIN |
| `PUID`, `PGID` | no | `1000` | owner of the files written to `/downloads` and `/media`; on an SMB share, mount with this uid and gid ([storage](docs/storage.md#on-an-smb-share-a-nas)) |
| `TZ` | no | `America/Toronto` | time zone of the schedule and the logs |
| `DATABASE_URL` | no | the compose `postgres` | the Postgres to use |
| `JELLYFIN_URL`, `JELLYFIN_API_KEY` | for Jellyfin | — | reload the library you pick in Settings → Jellyfin as soon as an episode lands |
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | for the AI helper | — | any OpenAI-compatible endpoint, like Ollama's `http://localhost:11434/v1`; without it, a release the code is unsure of waits for you |
| `MIGRATE_SONARR_URL`, `MIGRATE_SONARR_API_KEY` | for the Sonarr import | — | read once on the first start; Sonarr only gets GET requests |

**Tuning**, which you rarely change:

| Variable | Default | What it does |
|---|---|---|
| `JELLYFIN_RELOAD_GAP_SECONDS` | `30` | shortest gap between two Jellyfin reloads while many episodes land |
| `LOG_LEVEL` | `INFO` in the image | `DEBUG`, `INFO`, `WARNING` or `ERROR`; logs go to `./data/log/` |
| `LOG_RETENTION_DAYS` | `30` | days a log file is kept |
| `ZHCONVERT_URL` | `https://api.zhconvert.org` | 繁化姬, which turns Simplified subtitles into Traditional |
| `FONT_DIR`, `FONT_NAME` | `/app/fonts`, `GenSenRounded2 TW R` | the font subtitles are drawn with |

Folders: `/media` is your library, `/downloads` holds torrents while they seed, `/data` holds covers and logs, and `./data/postgres` is the database. Port 6881 (TCP and UDP) is the torrent port. Putting the library on a NAS, or moving an old database in: [docs/storage.md](docs/storage.md).

## Screens

<table>
<tr>
<td width="50%"><img src="docs/screenshots/schedule.webp" alt="Schedule"><br><b>Schedule</b>: the 新番表, by weekday, with what you track</td>
<td width="50%"><img src="docs/screenshots/my-anime.webp" alt="My anime"><br><b>My anime</b>: every show you have, and what is still missing</td>
</tr>
<tr>
<td><img src="docs/screenshots/anime.webp" alt="A show"><br><b>A show</b>: its RSS links, auto or manual, and each episode's release</td>
<td><img src="docs/screenshots/search.webp" alt="Search &amp; add"><br><b>Search &amp; add</b>: any anime on TMDB, old ones too, to Track or Backfill</td>
</tr>
<tr>
<td><img src="docs/screenshots/backfill.webp" alt="Backfill"><br><b>Backfill</b>: a season pack read before it downloads, and what will be burned in</td>
<td><img src="docs/screenshots/downloads.webp" alt="Downloads"><br><b>Downloads</b>: the built-in engine, seeding, and free space</td>
</tr>
<tr>
<td><img src="docs/screenshots/jobs.webp" alt="Job queues"><br><b>Job queues</b>: each step's queue, with retries and history</td>
<td><img src="docs/screenshots/settings.webp" alt="Settings"><br><b>Settings</b>: language, subgroup order, media, Jellyfin and more</td>
</tr>
</table>

## Motivation

Similar projects that do not fit all my needs:
- **AutoBangumi**: mature, but depends heavily on Mikan Project
  - I would like to use dmhy as the main source
  - and pick my favorite subgroup
- **xarr-rss**: exactly what I needed, but
  - it has a premium subscription
  - its author banned my IP, so I cannot log in or use the app.

Building or running it from source: [docs/development.md](docs/development.md).

## Attribution

Schedule data from [Bangumi](https://bgm.tv), and when Bangumi does not answer from [bangumi-data](https://github.com/bangumi-data/bangumi-data) (CC BY 4.0), [acgsecrets.hk](https://acgsecrets.hk) and [しょぼいカレンダー](https://cal.syoboi.jp). Show data and posters from [TMDB](https://www.themoviedb.org); this product uses the TMDB API but is not endorsed or certified by TMDB.

[![TheTVDB](https://www.thetvdb.com/images/attribution/logo1.png)](https://thetvdb.com/subscribe)

Metadata provided by [TheTVDB](https://thetvdb.com). Please consider [adding missing information or subscribing](https://thetvdb.com/subscribe).

## License

MIT
