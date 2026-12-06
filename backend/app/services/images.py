"""Covers and posters, downloaded once into /data/images and served by the app as WebP.

  /api/images/bangumi/cover/l/52/fe/418229_gcFij.jpg ← https://lain.bgm.tv/r/400/pic/cover/l/52/fe/418229_gcFij.jpg
  /api/images/tmdb/w342/o9H7ilP8QoNBTxTOF7ojWbbqbQl.jpg ← https://image.tmdb.org/t/p/w342/o9H7ilP8QoNBTxTOF7ojWbbqbQl.jpg
  /api/images/acgsecrets/img/af/af4edb78…/f85c18…b84d.jpg ← https://static.acgsecrets.hk/img/af/af4edb78…/f85c18…b84d.jpg

A new poster is a new file name on both sites, so a saved file never goes out of date.
"""
import asyncio
import io
import logging
import os
import re
import uuid
from pathlib import Path

import httpx
from PIL import Image

from app.config import get_settings
from app.services.http import client

log = logging.getLogger(__name__)
MAX_BYTES = 10 * 1024 * 1024
QUALITY = 75
TMDB = "https://image.tmdb.org/t/p/"
# Each site: the only paths it serves, and where they come from. Nothing else is ever fetched.
SITES: dict[str, tuple[re.Pattern, str]] = {
    "bangumi": (re.compile(r"cover/l/[0-9a-f]{2}/[0-9a-f]{2}/\d+_[A-Za-z0-9]+\.(?:jpg|jpeg|png|gif)"), "https://lain.bgm.tv/r/400/pic/"),
    "tmdb": (re.compile(r"w342/[A-Za-z0-9]+\.(?:jpg|png)"), TMDB),
    "acgsecrets": (re.compile(r"img/[0-9a-f]{2}/[0-9a-f]{32}/[0-9a-f]{64}\.(?:jpg|jpeg|png|webp|gif)"), "https://static.acgsecrets.hk/"),
}


def local_path(site: str, path: str) -> Path | None:
    rule = SITES.get(site)
    if rule is None or not rule[0].fullmatch(path):
        return None
    return get_settings().data_dir / "images" / site / Path(path).with_suffix(".webp")


def poster_src(url: str | None) -> str | None:
    """A TMDB poster URL as the app's own address; anything else gets the placeholder."""
    if not url or not url.startswith(TMDB) or local_path("tmdb", url[len(TMDB):]) is None:
        return None
    return f"/api/images/tmdb/{url[len(TMDB):]}"


def cover_src(cover_path: str | None) -> str | None:
    if not cover_path or local_path("bangumi", cover_path) is None:
        return None
    return f"/api/images/bangumi/{cover_path}"


def acgsecrets_cover_src(cover_path: str | None) -> str | None:
    """An acgsecrets cover (the Schedule's fallback when bgm.tv has none) as the app's own address."""
    if not cover_path or local_path("acgsecrets", cover_path) is None:
        return None
    return f"/api/images/acgsecrets/{cover_path}"


async def fetch(site: str, path: str) -> Path | None:
    """The saved file, downloading and saving it first when it is not there. None when the path is not allowed,
    the site does not answer with a picture, or it is larger than 10 MB."""
    dest = local_path(site, path)
    if dest is None:
        return None
    if dest.is_file():
        return dest
    body = bytearray()
    try:
        async with client().stream("GET", SITES[site][1] + path, headers={"Accept": "image/webp,image/*"}) as r:
            if r.status_code != 200:
                log.warning("image %s/%s: the site answered %s", site, path, r.status_code)
                return None
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    log.warning("image %s/%s: larger than %s bytes", site, path, MAX_BYTES)
                    return None
    except httpx.HTTPError as e:
        log.warning("image %s/%s: %r", site, path, e)
        return None
    try:
        await asyncio.to_thread(_save_webp, bytes(body), dest)
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        log.warning("image %s/%s: not saved: %r", site, path, e)
        return None
    return dest


def _save_webp(body: bytes, dest: Path) -> None:
    """WebP as sent, or converted at quality 75; written beside the target first, so a reader never sees half a file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(f".{dest.name}.{uuid.uuid4().hex}.partial")
    try:
        with Image.open(io.BytesIO(body)) as im:
            if im.format == "WEBP":
                im.verify()
                partial.write_bytes(body)
            else:
                alpha = "A" in im.getbands() or "transparency" in im.info
                im.convert("RGBA" if alpha else "RGB").save(partial, "WEBP", quality=QUALITY)
        os.replace(partial, dest)
    finally:
        partial.unlink(missing_ok=True)
