# Storage

Where AutoAnime keeps things, how to put the library on a NAS, and how to move an old database in.

## The folders

| Path in the container | What it holds |
|---|---|
| `/media` | your library: the Sonarr-style show folders Jellyfin or Plex reads |
| `/downloads` | torrents while they download and seed; `.autoanime/` holds convert work while it runs |
| `/data` | covers and posters as WebP in `images/` (safe to delete: they download again), and the logs in `log/` |
| `./data/postgres` | the database, in the `postgres` container (never delete it) |

When `/media` is a share that is not mounted, it looks empty: AutoAnime then copies nothing, deletes nothing and marks nothing missing until it is back, and a banner at the top of the page says the library can't be reached.

## On an SMB share (a NAS)

Mount the share on the host and bind it in, like `- /mnt/nas/anime:/media` in `docker-compose.yml`.

The mount decides who may write, not `PUID`/`PGID`: a CIFS share shows every file as the `uid` and `gid` it was mounted with, and AutoAnime's `chown` at start changes nothing on it. So mount with `uid=` and `gid=` equal to your `PUID` and `PGID`, like this line in `/etc/fstab`:

```
//192.168.1.10/anime  /mnt/nas/anime  cifs  credentials=/root/.smb-nas,uid=1000,gid=1000,iocharset=utf8  0  0
```

- A mismatch shows as `file_open (…) error: Permission denied` on the Downloads page, and every import fails the same way.
- A shared group works too: mount with `gid=` of `PGID` and `dir_mode=0775,file_mode=0664`.
- Mounting with no `uid`/`gid` makes everything owned by root, and AutoAnime can write nothing.

## Upgrading from the Docker volume

An install that kept the database in the Docker volume `autoanime_postgres_data`: copy it into the empty `./data/postgres` once, before the first start, or AutoAnime starts on a blank database and My anime shows no shows. The old volume stays until you remove it.

```bash
docker compose down
docker compose run --rm --no-deps -v autoanime_postgres_data:/old:ro --entrypoint sh postgres -c 'cp -a /old/. /var/lib/postgresql/data/'
docker compose up -d
```
